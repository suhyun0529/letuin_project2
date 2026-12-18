# -*- coding: utf-8 -*-

import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats


DATA = os.path.dirname(os.path.abspath(__file__))
TARGET = 3300.0

INPUTS = ['Si2H6', 'N2O', 'TN2', 'Pressure', 'Power', 'Temp']

SETPOINTS = [
    'chA_AO_mfc2_setpoint_Si2H6',
    'chA_AO_mfc3_setpoint_N2O',
    'chA_AO_mfc10_setpoint_TN2',
    'chA_VIR_APC_Setpoint',
    'USER RF SET',
    'chA_VIR_Heater_Temp_Set'
]

SENSORS = [
    'chA_AI_mfc2_flow_Si2H6',
    'chA_AI_mfc3_flow_N2O',
    'chA_AI_mfc10_flow_TN2',
    'chA_AI_Manometer_Pressure',
    'FORWARD POWER',
    'chA_VIR_Heater_Temp'
]


# %% 1. 데이터 읽기

def read_data_file(name):
    for suffix in ['.xlsx', '(2).xlsx']:
        path = os.path.join(DATA, name + suffix)
        if os.path.isfile(path):
            return pd.read_excel(path, engine='openpyxl')

    raise ValueError('data 폴더에서 파일을 찾을 수 없습니다: ' + name + '.xlsx')


def load_data():
    raw = read_data_file('data/pjt2_eqp_parameters')
    coord = read_data_file('data/pjt2_coordinate')
    thickness = read_data_file('data/pjt2_thickness')

    raw = raw.loc[raw['chA_VIR_Step_Name'] == 'Depo'].copy()
    if raw.empty:
        raise ValueError('설비 로그에 Depo 단계가 없습니다.')

    log = pd.DataFrame()
    log['datetime'] = pd.to_datetime(raw['datetime'])

    number = raw['chA_VIR_Recipe_Name'].str.split('_').str[3]
    log['WaferNo'] = 'Run#' + number.astype(int).astype(str)

    log['Time'] = pd.to_numeric(raw['chA_Recipe_CurrStep_MaxStepTime'])
    log['RF_on'] = pd.to_numeric(raw['RF POWER ON/OFF'])
    log['TMC_pressure'] = pd.to_numeric(raw['TMC_VIR_chA_Pressure'])
    log['Gauge_pressure'] = pd.to_numeric(raw['chA_AI_Leak_Gauge_Pressure'])

    for name, setpoint_col, sensor_col in zip(INPUTS, SETPOINTS, SENSORS):
        setting = raw[setpoint_col]

        if name == 'Pressure':
            # 예: "Auto 2250 0"에서 2250 추출
            setting = setting.astype(str).str.split().str[1]

        log['rep_' + name] = pd.to_numeric(setting)
        log['flow_' + name] = pd.to_numeric(raw[sensor_col])

    if log.isna().any().any():
        raise ValueError('분석에 사용하는 설비 로그에 빈값이 있습니다.')

    if 'REFLECT POWER' in raw.columns:
        log['Reflect_power'] = pd.to_numeric(
            raw['REFLECT POWER'], errors='coerce'
        ).replace([float('inf'), float('-inf')], float('nan'))

    log = log.sort_values('datetime').reset_index(drop=True)
    starts = log.groupby('WaferNo')['datetime'].transform('min')
    log['elapsed_s'] = (log['datetime'] - starts).dt.total_seconds()

    # 측정점 번호를 기준으로 좌표와 두께 연결
    coord.columns = coord.columns.str.strip()
    thickness.columns = thickness.columns.str.strip()
    thickness = thickness.rename(columns={'No': 'site'})

    waf = coord[['site', 'x', 'y']].merge(
        thickness, on='site', how='outer', validate='one_to_one'
    )
    waf = waf.sort_values('site').reset_index(drop=True)

    if waf.isna().any().any():
        raise ValueError('좌표와 두께 파일의 측정점 번호 및 빈칸을 확인하세요.')

    # 회귀분석에 사용할 웨이퍼 한 장당 한 행의 표
    rows = []

    for run, group in log.groupby('WaferNo'):
        if run not in waf.columns:
            raise ValueError(run + '의 두께 측정값이 없습니다.')

        values = waf[run]
        thickness_range = values.max() - values.min()

        row = {
            'WaferNo': run,
            'Run_number': int(run.split('#')[1]),
            'Start': group['datetime'].min(),
            'Time': group['Time'].mode().iloc[0],
            'Mean': values.mean(),
            'Center25': values[waf['site'].between(1, 25)].mean(),
            'Range': thickness_range,
            'U': 100 * thickness_range / (values.max() + values.min())
        }

        # 증착 중 가장 자주 기록된 설정값을 대표값으로 사용
        for name in INPUTS:
            row[name] = group['rep_' + name].mode().iloc[0]

        rows.append(row)

    table = pd.DataFrame(rows).sort_values('Run_number').reset_index(drop=True)
    table['Target_error'] = table['Mean'] - TARGET

    return log, waf, table


# %% 2. 동일 설정에서의 재현성

def repeat_table(table):
    repeated = table.sort_values('Start').copy()
    groups = repeated.groupby(INPUTS + ['Time'])

    repeated['Repeat_count'] = groups['WaferNo'].transform('size')
    repeated['Change_from_first'] = (
        repeated['Mean'] - groups['Mean'].transform('first')
    )

    return repeated.loc[repeated['Repeat_count'] >= 2].copy()


# %% 3. 센서 시계열

def sensor_trace(log, run, name, skip_seconds):
    trace = log.loc[log['WaferNo'] == run].copy()
    trace = trace.sort_values('datetime').reset_index(drop=True)

    stable = (trace['elapsed_s'] >= skip_seconds) & (trace['RF_on'] == 1)

    for parameter in INPUTS:
        setting = trace['rep_' + parameter]
        stable = stable & setting.eq(setting.mode().iloc[0])

    trace['Phase'] = '전환 / RF OFF'
    trace.loc[trace['elapsed_s'] < skip_seconds, 'Phase'] = '시작'
    trace.loc[stable, 'Phase'] = '유지'

    trace['Setpoint'] = trace['rep_' + name]
    trace['Measured'] = trace['flow_' + name]
    trace['Bias'] = trace['Measured'] - trace['Setpoint']

    denominator = trace['Setpoint'].abs().replace(0, np.nan)
    trace['Abs_error_pct'] = 100 * trace['Bias'].abs() / denominator

    return trace


def sensor_summary(trace, name, threshold):
    stable = trace.loc[trace['Phase'] == '유지']
    flag = (trace['Phase'] == '유지') & (trace['Abs_error_pct'] > threshold)

    gaps = trace['elapsed_s'].diff()
    normal_gap = gaps[gaps > 0].median()
    current = 0
    longest = 0

    for i in range(len(trace)):
        # 시간 간격이 크게 벌어지면 새 연속 구간으로 집계
        if gaps.iloc[i] > 1.5 * normal_gap:
            current = 0

        if flag.iloc[i]:
            current += 1
            longest = max(longest, current)
        else:
            current = 0

    return {
        '센서': name,
        '유지 중 측정 횟수': len(stable),
        '기준 초과 횟수': int(flag.sum()),
        '최장 연속 초과 횟수': longest,
        '유지 중 평균 편차': stable['Bias'].mean(),
        '유지 중 실측 표준편차': stable['Measured'].std(),
        '유지 중 실측 최소': stable['Measured'].min(),
        '유지 중 실측 최대': stable['Measured'].max()
    }


def sensor_ranking(log, table, name, threshold, skip_seconds):
    rows = []

    for run in table['WaferNo']:
        trace = sensor_trace(log, run, name, skip_seconds)
        row = sensor_summary(trace, name, threshold)

        if row['유지 중 측정 횟수'] > 0:
            row['WaferNo'] = run
            rows.append(row)

    if not rows:
        return pd.DataFrame()

    rank = pd.DataFrame(rows).drop(columns='센서')
    rank = rank.merge(table[['WaferNo', 'Mean', 'U']], on='WaferNo')
    columns = ['WaferNo'] + [col for col in rank.columns if col != 'WaferNo']

    return rank[columns].sort_values(
        ['최장 연속 초과 횟수', '유지 중 실측 표준편차'],
        ascending=False
    ).reset_index(drop=True)


# %% 4. 웨이퍼 히트맵과 두께 박스플롯

def heatmap_chart(waf, run, runs):
    low = waf[runs].min().min()
    high = waf[runs].max().max()

    if low == high:
        low -= 1
        high += 1

    fig, ax = plt.subplots(figsize=(3.5, 3.2))

    image = ax.tricontourf(
        waf['x'], waf['y'], waf[run],
        levels=np.linspace(low, high, 31),
        cmap='coolwarm'
    )

    ax.scatter(waf['x'], waf['y'], color='black', s=3, alpha=0.5)
    ax.set_aspect('equal')
    ax.set_title(f"{run} / {waf[run].mean():.1f} Å", fontsize=10)
    ax.set_xlabel('X (mm)')
    ax.set_ylabel('Y (mm)')
    ax.tick_params(labelsize=7)
    fig.colorbar(image, ax=ax, shrink=0.75)
    fig.tight_layout()

    return fig


def thickness_boxplot(waf, runs, target, lower, upper):
    fig, ax = plt.subplots(figsize=(11, 4.8))

    data = [waf[run].to_numpy() for run in runs]
    plot = ax.boxplot(
        data,
        widths=0.55,
        patch_artist=True,
        medianprops={'color': '#374151', 'linewidth': 1.4}
    )

    for box, values in zip(plot['boxes'], data):
        outside = (values < lower) | (values > upper)
        box.set_facecolor('#F59E0B' if outside.any() else '#FDE047')

    ax.axhline(upper, color='tab:red', linewidth=1.2,
               label=f'Upper {upper:,.1f} Å')
    ax.axhline(target, color='#4B5563', linestyle='--', linewidth=1.2,
               label=f'Target {target:,.1f} Å')
    ax.axhline(lower, color='tab:blue', linewidth=1.2,
               label=f'Lower {lower:,.1f} Å')

    ax.set_xticks(range(1, len(runs) + 1))
    ax.set_xticklabels(runs, rotation=45, ha='right', fontsize=8)
    ax.set_xlabel('Wafer ID')
    ax.set_ylabel('Thickness (Å)')
    ax.grid(axis='y', alpha=0.2)
    ax.legend(loc='upper left', bbox_to_anchor=(0, 1.13), ncol=3, fontsize=8)
    fig.tight_layout()

    return fig


# %% 5. OLS 회귀분석

def fit_model(table, output):
    if table['Time'].nunique() != 1:
        raise ValueError('증착 시간이 여러 수준입니다. Time을 회귀 입력에 포함해야 합니다.')

    x = table[INPUTS].to_numpy(dtype=float)
    y = table[output].to_numpy(dtype=float)

    low = x.min(axis=0)
    high = x.max(axis=0)
    center = (low + high) / 2
    scale = (high - low) / 2

    if (scale == 0).any():
        raise ValueError('실험에서 값이 변하지 않은 입력 변수가 있습니다.')

    z = (x - center) / scale
    design = np.column_stack([np.ones(len(y)), z])

    if len(y) <= design.shape[1]:
        raise ValueError('회귀 입력 수에 비해 웨이퍼 수가 부족합니다.')

    if np.linalg.matrix_rank(design) < design.shape[1]:
        raise ValueError('현재 실험 조합으로 변수별 효과를 분리할 수 없습니다.')

    coef = np.linalg.lstsq(design, y, rcond=None)[0]
    fitted = design @ coef
    ss_error = np.sum((y - fitted) ** 2)
    ss_total = np.sum((y - y.mean()) ** 2)
    dof = len(y) - design.shape[1]

    # 웨이퍼 한 장씩 빼고 학습한 뒤 제외했던 웨이퍼를 예측
    loo = []

    for i in range(len(y)):
        keep = np.arange(len(y)) != i
        train = design[keep]

        if np.linalg.matrix_rank(train) < train.shape[1]:
            raise ValueError('한 Run 제외 검증에서 회귀계수를 구할 수 없습니다.')

        beta = np.linalg.lstsq(train, y[keep], rcond=None)[0]
        loo.append(design[i] @ beta)

    loo = np.array(loo)

    return {
        'center': center,
        'scale': scale,
        'coef': coef,
        'r2': 1 - ss_error / ss_total if ss_total > 0 else np.nan,
        'loo_rmse': np.sqrt(np.mean((y - loo) ** 2)),
        'sigma': np.sqrt(ss_error / dof),
        'dof': dof,
        'inverse': np.linalg.pinv(design.T @ design),
        'details': pd.DataFrame({
            'WaferNo': table['WaferNo'],
            'Actual': y,
            'LOO_predicted': loo
        }),
        'effects': pd.DataFrame({
            '변수': INPUTS,
            '실험 최솟값': low,
            '실험 최댓값': high,
            '최소→최대 예측 변화량': 2 * coef[1:]
        })
    }


def predict_model(model, candidates):
    x = candidates[INPUTS].to_numpy(dtype=float)
    z = (x - model['center']) / model['scale']
    design = np.column_stack([np.ones(len(x)), z])

    predicted = design @ model['coef']
    leverage = np.sum((design @ model['inverse']) * design, axis=1)
    t_value = stats.t.ppf(0.975, model['dof'])
    margin = t_value * model['sigma'] * np.sqrt(1 + leverage)

    return predicted, predicted - margin, predicted + margin


# %% 6. 레시피 후보 탐색

def recipe_grid(table, base, first, second, target, tolerance, u_limit):
    levels_first = np.linspace(table[first].min(), table[first].max(), 21)
    levels_second = np.linspace(table[second].min(), table[second].max(), 21)
    rows = []

    for first_value in levels_first:
        for second_value in levels_second:
            row = base[INPUTS].to_dict()
            row[first] = first_value
            row[second] = second_value
            rows.append(row)

    candidates = pd.DataFrame(rows)

    for output in ['Mean', 'U']:
        model = fit_model(table, output)
        predicted, low, high = predict_model(model, candidates)
        candidates[output] = predicted
        candidates[output + '_low95'] = low
        candidates[output + '_high95'] = high

    candidates['Abs_error'] = (candidates['Mean'] - target).abs()
    keep = (
        (candidates['Abs_error'] <= tolerance)
        & candidates['U'].between(0, u_limit)
    )
    result = candidates.loc[keep].copy()

    tested = set(table[INPUTS].round(6).itertuples(index=False, name=None))
    result['조건 이력'] = [
        '실험한 조합' if row in tested else '새 조합'
        for row in result[INPUTS].round(6).itertuples(index=False, name=None)
    ]

    return result.sort_values(['U', 'Abs_error']).reset_index(drop=True)


# %% 7. 웨이퍼 평균 두께 Cpk

def capability(data, lsl, usl):
    if not np.isfinite([lsl, usl]).all() or lsl >= usl:
        raise ValueError('유한한 숫자를 입력하고 LSL < USL인지 확인하세요.')

    y = data.sort_values('Start')['Mean']

    if len(y) < 3:
        raise ValueError('같은 조건의 실측 웨이퍼 평균 두께를 3개 이상 입력하세요.')

    if not np.isfinite(y).all() or (y <= 0).any():
        raise ValueError('평균 두께는 0보다 큰 유한한 숫자여야 합니다.')

    moving_range = y.diff().abs().dropna()
    sigma = moving_range.mean() / 1.128

    if not np.isfinite(sigma) or sigma <= 0:
        raise ValueError('이동범위에서 유효한 표준편차를 추정할 수 없습니다.')

    mean = y.mean()
    cpu = (usl - mean) / (3 * sigma)
    cpl = (mean - lsl) / (3 * sigma)

    return {
        'n': len(y),
        'mean': mean,
        'sigma': sigma,
        'Cpu': cpu,
        'Cpl': cpl,
        'Cpk': min(cpu, cpl)
    }
