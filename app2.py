# -*- coding: utf-8 -*-

import os
import sys

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
from streamlit.web import cli as stcli

import project_2 as pj


NAMES = {
    'WaferNo': 'Run',
    'Start': '공정 시작 시간',
    'Time': '증착 설정 시간(s)',
    'Mean': '평균 두께(Å)',
    'Center25': '중앙 25점 평균(Å)',
    'Range': '최대−최소(Å)',
    'U': '불균일도(%)',
    'Target_error': '목표 대비 편차(Å)',
    'Abs_error': '목표 절대오차(Å)',
    'Repeat_count': '반복 수',
    'Change_from_first': '첫 Run 대비 변화(Å)'
}

UNITS = {
    'Si2H6': 'sccm',
    'N2O': 'sccm',
    'TN2': 'sccm',
    'Pressure': 'mTorr',
    'Power': 'W',
    'Temp': '°C'
}


@st.cache_data
def get_data():
    return pj.load_data()


def show_plot(fig):
    st.pyplot(fig)
    plt.close(fig)


# %% 1. 공정 결과와 재현성

def process_page(table):
    st.subheader('Run별 설비 설정과 두께 결과')

    cols = ['WaferNo'] + pj.INPUTS + [
        'Time', 'Mean', 'Target_error', 'Center25', 'Range', 'U'
    ]
    st.dataframe(table[cols].rename(columns=NAMES).round(2), hide_index=True)

    st.subheader('동일 설정에서의 재현성')
    repeats = pj.repeat_table(table)

    if repeats.empty:
        st.info('같은 설정과 증착 시간으로 반복한 Run이 없습니다.')
        return

    cols = [
        'Start', 'WaferNo', 'Mean', 'U', 'Change_from_first', 'Repeat_count'
    ] + pj.INPUTS
    st.dataframe(repeats[cols].rename(columns=NAMES).round(2), hide_index=True)


# %% 2. Run별 여섯 센서 시계열

def sensor_page(log, table):
    left, right = st.columns(2)
    run = left.selectbox('분석할 Run', table['WaferNo'].tolist())
    threshold = right.number_input(
        '설정값 대비 편차 탐색 기준(%)',
        min_value=0.1, value=3.0, step=0.5
    )

    with st.expander('분석 구간 설정'):
        skip = st.number_input(
            '유지 구간 집계에서 제외할 시작 시간(초)', 0, 15, 3
        )

    wafer = table.loc[table['WaferNo'] == run].iloc[0]
    st.write(
        f"{run} · 평균 두께 {wafer['Mean']:.2f} Å · "
        f"불균일도 {wafer['U']:.3f}%"
    )
    st.caption(
        '파란 실선은 실측값, 주황 점선은 설정값입니다. '
        '회색은 시작 구간, 빨간 점은 유지 중 편차 기준을 초과한 시점입니다.'
    )

    fig, axes = plt.subplots(
        3, 2, figsize=(10, 7.2), sharex=True, constrained_layout=True
    )
    traces = {}
    summaries = []

    for ax, name in zip(axes.flat, pj.INPUTS):
        trace = pj.sensor_trace(log, run, name, skip)
        traces[name] = trace
        summaries.append(pj.sensor_summary(trace, name, threshold))

        flag = (trace['Phase'] == '유지') & (trace['Abs_error_pct'] > threshold)

        ax.axvspan(0, skip, color='gray', alpha=0.13)
        ax.plot(
            trace['elapsed_s'], trace['Measured'],
            color='tab:blue', linewidth=1.5, marker='.', markersize=3
        )
        ax.plot(
            trace['elapsed_s'], trace['Setpoint'],
            color='tab:orange', linestyle='--', linewidth=1.4
        )
        ax.scatter(
            trace.loc[flag, 'elapsed_s'], trace.loc[flag, 'Measured'],
            color='red', s=18, zorder=4
        )
        # 작은 편차가 과도하게 확대되지 않도록 Y축 표시 폭을 확보합니다.
        setpoint = trace['Setpoint']
        measured = trace['Measured']
        reference = setpoint.abs().max()

        if reference == 0:
            reference = max(measured.abs().max(), 1.0)

        half_width = reference * threshold / 100
        lower = min(measured.min(), setpoint.min() - half_width)
        upper = max(measured.max(), setpoint.max() + half_width)

        padding = (upper - lower) * 0.04
        ax.set_ylim(lower - padding, upper + padding)
        if name == 'Power':
            ax.lines[0].set_label('Forward Power')
            ax.lines[1].set_label('RF Setpoint')

            if 'Reflect_power' in trace.columns:
                reflected = trace['Reflect_power']

                if reflected.notna().any():
                    ax.plot(
                        trace['elapsed_s'],
                        reflected,
                        color='tab:purple',
                        marker='.',
                        markersize=4,
                        linewidth=1.4,
                        label='Reflect Power'
                    )

                    lower, upper = ax.get_ylim()
                    if reflected.min() <= lower or reflected.max() >= upper:
                        lower = min(lower, reflected.min())
                        upper = max(upper, reflected.max())
                        padding = (upper - lower) * 0.04
                        ax.set_ylim(lower - padding, upper + padding)

            ax.legend(fontsize=8, loc='best')

        ax.set_title(name, fontsize=10)
        ax.set_ylabel(UNITS[name])
        ax.ticklabel_format(axis='y', style='plain', useOffset=False)
        ax.grid(alpha=0.2)

    axes[2, 0].set_xlabel('Time from Depo start (s)')
    axes[2, 1].set_xlabel('Time from Depo start (s)')
    show_plot(fig)

    with st.expander('센서별 편차와 실측 범위'):
        st.dataframe(pd.DataFrame(summaries).round(3), hide_index=True)
        st.caption(
            '최장 연속 초과는 기준을 연달아 벗어난 측정 횟수입니다. '
            '유지 구간은 RF가 켜져 있고 대표 설정값이 유지된 시점입니다.'
        )
        temperature = traces['Temp']['Measured']
        st.write(
            f"히터 센서 · 시작 {temperature.iloc[0]:.1f} °C → "
            f"종료 {temperature.iloc[-1]:.1f} °C "
            f"({temperature.iloc[-1] - temperature.iloc[0]:+.1f} °C)"
        )

    with st.expander('압력 채널 교차 확인'):
        pressure = traces['Pressure'].set_index('elapsed_s')
        chart = pressure[
            ['Setpoint', 'Measured', 'TMC_pressure', 'Gauge_pressure']
        ].copy()
        chart.columns = ['설정 압력', 'Manometer', 'TMC', 'Leak gauge']
        st.line_chart(chart)

    with st.expander('다른 Run과 이상 후보 비교'):
        name = st.selectbox('비교할 센서', pj.INPUTS, index=3)
        rank = pj.sensor_ranking(log, table, name, threshold, skip)

        if rank.empty:
            st.info('현재 설정에서 집계할 유지 구간이 없습니다.')
        else:
            st.dataframe(rank.rename(columns=NAMES).round(3), hide_index=True)


# %% 3. 웨이퍼 히트맵

def map_page(waf, table):
    runs = table['WaferNo'].tolist()
    defaults = [run for run in ['Run#1', 'Run#6', 'Run#7', 'Run#8'] if run in runs]
    selected = st.multiselect('비교할 웨이퍼', runs, default=defaults)

    if not selected:
        st.info('비교할 웨이퍼를 선택하세요.')
        return

    for start in range(0, len(selected), 4):
        columns = st.columns(4)

        for column, run in zip(columns, selected[start:start + 4]):
            fig = pj.heatmap_chart(waf, run, runs)
            column.pyplot(fig)
            plt.close(fig)

    cols = ['WaferNo', 'Mean', 'Center25', 'Range', 'U']
    summary = table.loc[table['WaferNo'].isin(selected), cols]
    st.dataframe(summary.rename(columns=NAMES).round(2), hide_index=True)


# %% 4. 웨이퍼별 두께 분포

def thickness_page(waf, table):
    runs = table['WaferNo'].tolist()

    if 'Prerun1' in waf.columns:
        if st.checkbox('Prerun1 함께 표시', value=True):
            runs.append('Prerun1')

    left, right = st.columns(2)
    target = left.number_input(
        '목표 두께(Å)', min_value=0.1, value=pj.TARGET,
        key='boxplot_target'
    )
    percent = right.number_input(
        '측정점 비교 범위(±%)', min_value=0.01, max_value=99.99,
        value=10.0, step=0.5, key='boxplot_percent'
    )

    width = target * percent / 100
    lower = target - width
    upper = target + width

    show_plot(pj.thickness_boxplot(waf, runs, target, lower, upper))
    st.caption(
        '박스 하나는 웨이퍼 한 장의 위치별 두께 분포입니다. '
        '주황색은 가정한 비교 범위를 벗어난 측정점이 있는 웨이퍼입니다.'
    )

    with st.expander('Run별 범위 밖 측정점 확인'):
        rows = []

        for run in runs:
            values = waf[run]
            rows.append({
                'Run': run,
                '평균 두께(Å)': values.mean(),
                '최소 두께(Å)': values.min(),
                '최대 두께(Å)': values.max(),
                '하한 미만 점 수': int((values < lower).sum()),
                '상한 초과 점 수': int((values > upper).sum())
            })

        st.dataframe(pd.DataFrame(rows).round(3), hide_index=True)


# %% 5. OLS 및 상관계수

def correlation_chart(table):
    cols = pj.INPUTS + ['Mean', 'U']
    corr = table[cols].corr()

    fig, ax = plt.subplots(figsize=(7, 5.3))
    image = ax.imshow(corr, cmap='coolwarm', vmin=-1, vmax=1)

    ax.set_xticks(range(len(cols)))
    ax.set_yticks(range(len(cols)))
    ax.set_xticklabels(cols, rotation=40, ha='right')
    ax.set_yticklabels(cols)

    for i in range(len(cols)):
        for j in range(len(cols)):
            value = corr.iloc[i, j]
            color = 'white' if abs(value) > 0.65 else 'black'
            ax.text(
                j, i, f'{value:.2f}',
                ha='center', va='center', fontsize=8, color=color
            )

    fig.colorbar(image, ax=ax, label='Pearson r', shrink=0.85)
    fig.tight_layout()
    return fig


def model_page(log, table):
    left, right = st.columns(2)
    outputs = {
        '중앙 25점 평균 두께': 'Center25',
        '전체 평균 두께': 'Mean',
        '불균일도': 'U'
    }
    label = left.radio('예측 항목', list(outputs), index=1, horizontal=True)
    source = right.radio(
        '입력 데이터',
        ['Recipe 설정값', 'Flow 센서 실측값'],
        horizontal=True
    )
    output = outputs[label]
    unit = '%p' if output == 'U' else 'Å'
    axis_unit = '%' if output == 'U' else 'Å'
    data = table.copy()

    if source == 'Flow 센서 실측값':
        rows = []

        for run in data['WaferNo']:
            trace = pj.sensor_trace(log, run, pj.INPUTS[0], 3)
            stable = trace.loc[trace['Phase'] == '유지']

            if stable.empty:
                st.info(f'{run}의 유지 구간 센서 실측값이 없습니다.')
                return

            row = {
                name: stable['flow_' + name].mean()
                for name in pj.INPUTS
            }
            row['WaferNo'] = run
            rows.append(row)

        data = data.drop(columns=pj.INPUTS).merge(
            pd.DataFrame(rows), on='WaferNo', validate='one_to_one'
        )
        st.caption('Flow는 각 Run의 유지 구간 센서 평균입니다. 시작 3초를 제외합니다.')

    model = pj.fit_model(data, output)
    slopes = model['coef'][1:] / model['scale']
    intercept = model['coef'][0] - sum(slopes * model['center'])
    fitted = data[pj.INPUTS].to_numpy() @ slopes + intercept
    actual = data[output].to_numpy()
    error = fitted - actual
    rmse = (error ** 2).mean() ** 0.5
    output_sd = data[output].std(ddof=0)

    a, b, c = st.columns(3)
    a.metric('학습 R²', f"{model['r2']:.3f}")
    b.metric('학습 RMSE', f'{rmse:.2f} {unit}')
    c.metric('한 Run 제외 검증 RMSE', f"{model['loo_rmse']:.2f} {unit}")

    effects = model['effects'].copy()
    effects['원단위 계수'] = slopes
    effects['표준화 계수 β'] = (
        slopes * data[pj.INPUTS].std(ddof=0).to_numpy() / output_sd
        if output_sd > 0 else float('nan')
    )
    effects['절댓값'] = effects['표준화 계수 β'].abs()
    effects = effects.sort_values('절댓값', ascending=False)

    fig, (fit_ax, coef_ax) = plt.subplots(1, 2, figsize=(11, 4.2))

    low = min(actual.min(), fitted.min())
    high = max(actual.max(), fitted.max())
    pad = max((high - low) * 0.07, 0.001)
    bounds = (low - pad, high + pad)

    fit_ax.scatter(actual, fitted, color='tab:blue', alpha=0.8)
    fit_ax.plot(bounds, bounds, '--', color='tab:red', label='Actual = Fitted')
    fit_ax.set(
        xlim=bounds,
        ylim=bounds,
        xlabel=f'Actual ({axis_unit})',
        ylabel=f'Fitted ({axis_unit})',
        title='Actual vs. fitted'
    )
    fit_ax.set_aspect('equal', adjustable='box')
    fit_ax.grid(alpha=0.2)
    fit_ax.legend(fontsize=8)

    if output_sd > 0:
        beta = effects['표준화 계수 β']
        colors = ['tab:blue' if value >= 0 else 'tab:orange' for value in beta]
        coef_ax.barh(effects['변수'], beta, color=colors)
        coef_ax.invert_yaxis()
        coef_ax.axvline(0, color='gray', linewidth=0.8)
        coef_ax.set_xlabel('Standardized coefficient (beta)')
        coef_ax.grid(axis='x', alpha=0.2)
    else:
        coef_ax.text(
            0.5, 0.5, 'Constant response',
            ha='center', va='center', transform=coef_ax.transAxes
        )
        coef_ax.set_axis_off()

    coef_ax.set_title('Coefficient comparison')
    fig.tight_layout()
    show_plot(fig)

    st.caption(
        '왼쪽은 학습 데이터 적합 결과입니다. 오른쪽 β는 다른 입력을 고정한 상태에서 '
        '입력이 1표준편차 증가할 때 출력이 몇 표준편차 변하는지 나타냅니다.'
    )

    if output_sd > 0:
        strongest = effects.iloc[0]
        st.write(
            f"절댓값이 가장 큰 표준화 계수 · {strongest['변수']} "
            f"({strongest['표준화 계수 β']:+.3f})"
        )

    st.dataframe(effects.drop(columns='절댓값').round(4), hide_index=True)

    equation = f'{output} = {intercept:.4f}'
    for name, slope in zip(pj.INPUTS, slopes):
        equation += f' {slope:+.5f} × {name}'
    st.code(equation, language='text')

    st.subheader('Run별 실측값과 예측 오차')
    detail = data[['WaferNo'] + pj.INPUTS].copy()
    detail['실측값'] = actual
    detail['학습 예측값'] = fitted
    detail['학습 오차(예측−실측)'] = error
    detail['한 Run 제외 예측값'] = model['details']['LOO_predicted'].to_numpy()
    detail['검증 오차(예측−실측)'] = detail['한 Run 제외 예측값'] - actual
    st.dataframe(detail.rename(columns=NAMES).round(3), hide_index=True)

    with st.expander('실측값과 한 Run 제외 예측값 추이'):
        fig, ax = plt.subplots(figsize=(9, 3.2))
        positions = range(len(detail))
        ax.plot(positions, actual, 'o-', label='Measured', markersize=4)
        ax.plot(
            positions, detail['한 Run 제외 예측값'], 's--',
            label='Leave-one-run-out', markersize=4
        )
        ax.set_xticks(list(positions))
        ax.set_xticklabels(detail['WaferNo'], rotation=45, ha='right', fontsize=8)
        ax.set_ylabel(axis_unit)
        ax.grid(alpha=0.2)
        ax.legend(fontsize=8)
        fig.tight_layout()
        show_plot(fig)

    with st.expander('상관계수 히트맵'):
        show_plot(correlation_chart(data))


# %% 6. 레시피 후보 탐색

def recipe_page(table):
    run = st.selectbox('기준 Run', table['WaferNo'].tolist())
    base = table.set_index('WaferNo').loc[run]

    left, right = st.columns(2)
    first = left.selectbox('조정 변수 1', pj.INPUTS)
    others = [name for name in pj.INPUTS if name != first]
    default = others.index('Power') if 'Power' in others else 0
    second = right.selectbox('조정 변수 2', others, index=default)

    st.write(
        f"기준 실측값 · 평균 두께 {base['Mean']:.2f} Å · "
        f"불균일도 {base['U']:.3f}%"
    )

    a, b, c = st.columns(3)
    target = a.number_input('목표 두께(Å)', value=pj.TARGET)
    tolerance = b.number_input(
        '후보 탐색 허용 오차(±Å)', min_value=0.0, value=30.0
    )
    limit = c.number_input(
        '최대 불균일도(%)', min_value=0.0,
        value=float(base['U']), format='%.3f', key='limit_' + run
    )

    observed = table.copy()
    observed['Abs_error'] = (observed['Mean'] - target).abs()
    keep = (observed['Abs_error'] <= tolerance) & (observed['U'] <= limit)

    cols = ['WaferNo'] + pj.INPUTS + ['Mean', 'U', 'Abs_error']
    passed = observed.loc[keep, cols].sort_values(['U', 'Abs_error'])

    with st.expander(f'같은 목표를 만족한 기존 실측 Run · {len(passed)}개'):
        if passed.empty:
            st.write('두께와 불균일도 조건을 함께 만족한 실측 Run이 없습니다.')
        else:
            st.dataframe(passed.rename(columns=NAMES).round(3), hide_index=True)

    st.session_state.pop('cpk_candidates', None)
    st.subheader('OLS 예측 후보')
    result = pj.recipe_grid(table, base, first, second, target, tolerance, limit)

    if result.empty:
        st.info('현재 탐색 조건을 만족하는 예측 조합이 없습니다.')
        return

    st.write(f'441개 조합 중 {len(result)}개 통과 · 불균일도 순 상위 10개')

    cols = ['조건 이력'] + pj.INPUTS + [
        'Mean', 'Abs_error', 'U',
        'Mean_low95', 'Mean_high95', 'U_low95', 'U_high95'
    ]
    top = result.head(10).reset_index(drop=True)
    display = top[cols].rename(columns={
        'Mean': '예측 두께(Å)',
        'Abs_error': '목표 절대오차(Å)',
        'U': '예측 불균일도(%)',
        'Mean_low95': '두께 예측 하한(Å)',
        'Mean_high95': '두께 예측 상한(Å)',
        'U_low95': '불균일도 예측 하한(%)',
        'U_high95': '불균일도 예측 상한(%)'
    })
    display.insert(0, '6번 후보 번호', range(1, len(top) + 1))
    st.dataframe(display.round(3), hide_index=True)

    st.session_state['cpk_candidates'] = {
        'rows': top[['조건 이력'] + pj.INPUTS + ['Mean', 'U']].copy(),
        'run': run,
        'time': float(base['Time']),
        'target': float(target),
        'sigma': float(pj.fit_model(table, 'Mean')['sigma'])
    }
    st.caption('7번 평균 두께 Cpk에서 위 후보의 Cpk를 한 번에 비교할 수 있습니다.')
    st.caption(
        '선택한 두 변수만 바꾸고 나머지는 기준 Run의 설정으로 고정합니다. '
        '상·하한은 다음 웨이퍼 한 장에 대한 모델 기반 95% 예측구간입니다.'
    )


# %% 7. 기존 반복 레시피와 새 레시피의 Cpk

def cpk_page(table):
    source = st.radio(
        '계산할 데이터',
        ['기존 반복 레시피', 'OLS 후보 시뮬레이션', '새 레시피의 확인 실험'],
        horizontal=True
    )

    candidates = st.session_state.get('cpk_candidates')
    simulation = source == 'OLS 후보 시뮬레이션'
    default_target = float(pj.TARGET)
    experiments = []

    if source == '기존 반복 레시피':
        repeats = pj.repeat_table(table)
        eligible = repeats.loc[repeats['Repeat_count'] >= 3]

        if eligible.empty:
            st.info('같은 설정과 증착 시간으로 3장 이상 반복한 그룹이 없습니다.')
            return

        for _, group in eligible.groupby(pj.INPUTS + ['Time'], sort=False):
            group = group.sort_values('Start').reset_index(drop=True)
            experiments.append((' · '.join(group['WaferNo']), group))

    elif simulation:
        if candidates is None:
            st.info('6번 레시피 후보 탐색에서 OLS 예측 후보를 먼저 확인하세요.')
            return

        default_target = candidates['target']
        st.write(f"기준 {candidates['run']} · 6번 OLS 후보 {len(candidates['rows'])}개")
        sigma = st.number_input(
            '공통 웨이퍼 간 표준편차 σ (Å)',
            min_value=0.001,
            value=max(0.001, candidates['sigma']),
            step=1.0,
            format='%.3f',
            key='candidate_batch_sigma'
        )
        st.caption(
            '기본 σ는 두께 OLS 모델의 잔차 표준편차이며 모든 후보에 동일하게 적용합니다.'
        )

    else:
        default_name = ''

        if candidates is not None:
            default_target = candidates['target']
            rows = candidates['rows']
            selected = st.selectbox(
                '확인 실험 후보',
                [None] + list(rows.index),
                format_func=lambda i: '직접 입력' if i is None else f'6번 후보 {i + 1}'
            )

            if selected is not None:
                candidate = rows.loc[selected]
                default_name = f"후보 {selected + 1} · 기준 {candidates['run']}"
                settings = candidate[pj.INPUTS].to_dict()
                settings['증착 시간(s)'] = candidates['time']
                st.dataframe(pd.DataFrame([settings]).round(3), hide_index=True)

        recipe_name = st.text_input('확인 실험 레시피 이름', value=default_name)
        thickness_text = st.text_area(
            '웨이퍼별 실측 평균 두께(Å)',
            placeholder=(
                '같은 레시피로 증착한 웨이퍼의 평균 두께를 공정 순서대로 '
                '한 줄에 하나씩 입력하세요.'
            ),
            height=140
        )

        lines = [
            line.strip() for line in thickness_text.splitlines()
            if line.strip()
        ]

        if len(lines) < 3:
            st.info('같은 후보의 실측 평균 두께를 3개 이상 입력하세요.')
            return

        try:
            thickness = [float(line.replace(',', '')) for line in lines]
        except ValueError:
            st.error('한 줄에 두께 숫자 하나만 입력하세요. 예: 3298.52')
            return

        group = pd.DataFrame({
            'Start': range(len(thickness)),
            'WaferNo': [f'Wafer {i + 1}' for i in range(len(thickness))],
            'Mean': thickness
        })
        experiments.append((recipe_name.strip() or '새 레시피 확인 실험', group))

    mode = st.radio(
        '규격 설정 방법',
        ['목표 대비 ±%로 설정', 'LSL·USL 직접 입력'],
        horizontal=True
    )

    left, right = st.columns(2)

    if mode == '목표 대비 ±%로 설정':
        target = left.number_input(
            '목표 두께(Å)', min_value=0.1, value=default_target
        )
        percent = right.number_input(
            '허용 범위(±%)', min_value=0.01, max_value=99.99,
            value=3.0, step=0.1, format='%.2f'
        )
        width = target * percent / 100
        lsl = target - width
        usl = target + width
        st.caption('입력한 허용률을 적용한 가정 규격입니다.')

    else:
        target = default_target
        low_text = left.text_input('하한 규격 LSL (Å)')
        high_text = right.text_input('상한 규격 USL (Å)')

        if not low_text.strip() or not high_text.strip():
            st.info('LSL과 USL을 모두 입력하세요.')
            return

        try:
            lsl = float(low_text.replace(',', ''))
            usl = float(high_text.replace(',', ''))
        except ValueError:
            st.error('LSL과 USL에는 숫자를 입력하세요.')
            return

    if not float('-inf') < lsl < usl < float('inf'):
        st.error('유한한 숫자를 입력하고 LSL < USL인지 확인하세요.')
        return

    if simulation:
        comparison = candidates['rows'].copy()
        comparison.insert(0, '6번 후보 번호', comparison.index + 1)
        comparison['증착 시간(s)'] = candidates['time']
        comparison['규격 중심 편차(Å)'] = (
            comparison['Mean'] - (lsl + usl) / 2
        ).abs()
        comparison['Cpu'] = (usl - comparison['Mean']) / (3 * sigma)
        comparison['Cpl'] = (comparison['Mean'] - lsl) / (3 * sigma)
        comparison['가정 기반 Cpk'] = comparison[['Cpu', 'Cpl']].min(axis=1)
        comparison = comparison.sort_values(
            ['가정 기반 Cpk', 'U', '6번 후보 번호'],
            ascending=[False, True, True]
        )
        best = comparison.iloc[0]

        a, b, c = st.columns(3)
        a.metric('LSL', f'{lsl:,.2f} Å')
        b.metric('USL', f'{usl:,.2f} Å')
        c.metric('가정 기반 Cpk 최고값', f"{best['가정 기반 Cpk']:.3f}")

        summary = (
            f"검증 우선 후보 · 6번 후보 {best['6번 후보 번호']} · "
            f"예측 두께 {best['Mean']:,.2f} Å · 예측 불균일도 {best['U']:.3f}%"
        )

        if best['가정 기반 Cpk'] < 0:
            st.warning('모든 후보의 예측 평균 두께가 입력한 규격 범위 밖에 있습니다.')
        else:
            st.success(summary)

        columns = [
            '6번 후보 번호', '가정 기반 Cpk', 'Mean', 'U', '규격 중심 편차(Å)',
            'Cpu', 'Cpl', '조건 이력'
        ] + pj.INPUTS + ['증착 시간(s)']
        display = comparison[columns].rename(columns={
            'Mean': '예측 두께(Å)', 'U': '예측 불균일도(%)'
        })
        st.dataframe(display.round(3), hide_index=True, height=390)
        st.caption(
            'Cpk 내림차순으로 표시합니다. Cpk가 같으면 예측 불균일도가 낮은 '
            '후보를 우선합니다. 공통 σ에서는 예측 평균이 규격 중앙에 가까울수록 '
            'Cpk가 높습니다. 실제 Cpk는 동일 레시피의 반복 실험으로 확인합니다.'
        )
        return

    for title, group in experiments:
        st.subheader(title)

        try:
            result = pj.capability(group, lsl, usl)
        except ValueError as error:
            st.info(str(error))
            continue

        a, b, c = st.columns(3)
        a.metric('LSL', f'{lsl:,.2f} Å')
        b.metric('USL', f'{usl:,.2f} Å')
        c.metric('실측 기반 Cpk 추정값', f"{result['Cpk']:.3f}")

        fig, ax = plt.subplots(figsize=(9, 3.6))
        x = group.index
        y = group['Mean']
        outside = (y < lsl) | (y > usl)

        ax.axhspan(lsl, usl, color='seagreen', alpha=0.07)
        ax.axhline(
            lsl, color='tab:blue', linestyle='--', label=f'LSL {lsl:,.1f} Å'
        )
        ax.axhline(
            usl, color='tab:red', linestyle='--', label=f'USL {usl:,.1f} Å'
        )
        ax.axhline(
            target, color='gray', linestyle=':', label=f'Target {target:,.1f} Å'
        )
        ax.plot(x, y, 'ko-', linewidth=1.5, label='Measured wafer mean')

        if outside.any():
            ax.scatter(
                x[outside], y[outside], color='red',
                s=55, zorder=5, label='Outside specification'
            )

        ax.set_xticks(list(x))
        ax.set_xticklabels(group['WaferNo'], rotation=30, ha='right')
        ax.set_xlabel('Process order')
        ax.set_ylabel('Mean thickness (Å)')
        ax.ticklabel_format(axis='y', style='plain', useOffset=False)
        ax.grid(axis='y', alpha=0.2)
        ax.legend(fontsize=8)
        fig.tight_layout()
        show_plot(fig)

        st.caption(
            f"웨이퍼 {result['n']}장 · 실측 평균 {result['mean']:,.2f} Å · "
            f"추정 σ {result['sigma']:.2f} Å · 규격 밖 {int(outside.sum())}장"
        )

    st.caption('실측 σ는 공정 순서에 따른 평균 이동범위 ÷ 1.128로 추정합니다.')


# %% 메인 화면과 Spyder 실행

def main():
    st.set_page_config(page_title='PECVD 공정 분석', layout='wide')

    if st.sidebar.button('엑셀 다시 읽기'):
        get_data.clear()
        st.session_state.pop('cpk_candidates', None)

    menus = [
        '1. 데이터 분석',
        '2. 시계열 자료',
        '3. 웨이퍼 히트맵',
        '4. 웨이퍼별 두께 분포',
        '5. OLS와 상관계수',
        '6. 레시피 후보 탐색',
        '7. 평균 두께 Cpk'
    ]

    menu = st.sidebar.radio('PECVD 공정 분석', menus)
    st.header(menu)

    try:
        log, waf, table = get_data()

        if menu == menus[0]:
            process_page(table)
        elif menu == menus[1]:
            sensor_page(log, table)
        elif menu == menus[2]:
            map_page(waf, table)
        elif menu == menus[3]:
            thickness_page(waf, table)
        elif menu == menus[4]:
            model_page(log, table)
        elif menu == menus[5]:
            recipe_page(table)
        else:
            cpk_page(table)

    except (ValueError, KeyError, FileNotFoundError) as error:
        st.error(str(error))


if __name__ == '__main__':
    if st.runtime.exists():
        main()
    else:
        sys.argv = ['streamlit', 'run', os.path.abspath(__file__)]
        sys.exit(stcli.main())
