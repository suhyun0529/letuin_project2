# -*- coding: utf-8 -*-

import os
import sys

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
from streamlit.web import cli as stcli

import letuin_project2 as pj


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

        st.dataframe(pd.DataFrame(rows).round(2), hide_index=True)


# %% 5. 상관계수와 OLS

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


def model_page(table):
    st.subheader('레시피와 계측 결과의 상관계수')
    show_plot(correlation_chart(table))
    st.caption('Mean은 웨이퍼 평균 두께, U는 불균일도입니다.')

    st.subheader('OLS 회귀분석')
    label = st.radio('예측 항목', ['평균 두께', '불균일도'], horizontal=True)
    output = 'Mean' if label == '평균 두께' else 'U'
    unit = 'Å' if output == 'Mean' else '%p'

    model = pj.fit_model(table, output)

    left, right = st.columns(2)
    left.metric('학습 R²', f"{model['r2']:.3f}")
    right.metric('한 Run 제외 검증 RMSE', f"{model['loo_rmse']:.2f} {unit}")

    st.subheader('입력 변수별 예측 변화량')
    st.dataframe(model['effects'].round(3), hide_index=True)

    # 원래 설비 설정값 단위로 회귀식 표시
    slopes = model['coef'][1:] / model['scale']
    intercept = model['coef'][0] - sum(slopes * model['center'])

    equation = f'{output} = {intercept:.4f}'
    for name, slope in zip(pj.INPUTS, slopes):
        equation += f' {slope:+.5f} × {name}'
    st.code(equation, language='text')

    st.subheader('실측값과 한 Run 제외 예측값')
    details = model['details']
    positions = list(range(len(details)))

    fig, ax = plt.subplots(figsize=(9, 3.2))
    ax.plot(positions, details['Actual'], 'o-', label='Measured', markersize=4)
    ax.plot(
        positions, details['LOO_predicted'], 's--',
        label='Leave-one-run-out prediction', markersize=4
    )
    ax.set_xticks(positions)
    ax.set_xticklabels(details['WaferNo'], rotation=45, ha='right', fontsize=8)
    ax.set_ylabel('Mean thickness (Å)' if output == 'Mean' else 'U (%)')
    ax.grid(alpha=0.2)
    ax.legend(fontsize=8)
    fig.tight_layout()
    show_plot(fig)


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
    display = result[cols].rename(columns={
        'Mean': '예측 두께(Å)',
        'Abs_error': '목표 절대오차(Å)',
        'U': '예측 불균일도(%)',
        'Mean_low95': '두께 예측 하한(Å)',
        'Mean_high95': '두께 예측 상한(Å)',
        'U_low95': '불균일도 예측 하한(%)',
        'U_high95': '불균일도 예측 상한(%)'
    })
    st.dataframe(display.head(10).round(3), hide_index=True)
    top = result.head(10).reset_index(drop=True)

    selected = st.selectbox(
        'Cpk 화면으로 가져갈 후보',
        list(top.index),
        format_func=lambda i: (
            f"{i + 1}번 · {first} {top.loc[i, first]:.3f} · "
            f"{second} {top.loc[i, second]:.3f} · "
            f"예측 두께 {top.loc[i, 'Mean']:.2f} Å"
        )
    )

    if st.button('선택한 후보를 Cpk 화면에 저장'):
        candidate = top.loc[selected]
        model = pj.fit_model(table, 'Mean')

        st.session_state['cpk_candidate'] = {
            'name': f"후보 {selected + 1} · 기준 {run}",
            'settings': candidate[pj.INPUTS].to_dict(),
            'time': float(base['Time']),
            'target': float(target),
            'mean': float(candidate['Mean']),
            'uniformity': float(candidate['U']),
            'sigma': float(model['sigma'])
        }

        st.success('저장했습니다. 왼쪽 메뉴에서 7번 평균 두께 Cpk를 여세요.')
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

    candidate = st.session_state.get('cpk_candidate')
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

    else:
        if candidate is not None:
            default_target = candidate['target']

            st.write(
                f"{candidate['name']} · 예측 두께 {candidate['mean']:.2f} Å · "
                f"예측 불균일도 {candidate['uniformity']:.3f}%"
            )

            settings = candidate['settings'].copy()
            settings['증착 시간(s)'] = candidate['time']
            st.dataframe(pd.DataFrame([settings]).round(3), hide_index=True)

        if simulation:
            if candidate is None:
                st.info('6번 레시피 후보 탐색에서 후보를 하나 저장하세요.')
                return

            sigma = st.number_input(
                '가정한 웨이퍼 간 표준편차 σ (Å)',
                min_value=0.001,
                value=max(0.001, candidate['sigma']),
                step=1.0,
                format='%.3f',
                key='candidate_sigma'
            )
            st.caption(
                '기본 σ는 기존 두께 회귀모델의 잔차 표준편차입니다. '
                '새 레시피의 반복 변동을 가정하여 계산하는 값입니다.'
            )

        else:
            default_name = candidate['name'] if candidate is not None else ''
            recipe_name = st.text_input('확인 실험 레시피 이름', value=default_name)
            thickness_text = st.text_area(
                '웨이퍼별 실측 평균 두께(Å)',
                placeholder='같은 레시피로 증착한 웨이퍼의 평균 두께를 공정 순서대로 한 줄에 하나씩 입력하세요.',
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
        mean = candidate['mean']
        cpu = (usl - mean) / (3 * sigma)
        cpl = (mean - lsl) / (3 * sigma)

        a, b, c = st.columns(3)
        a.metric('LSL', f'{lsl:,.2f} Å')
        b.metric('USL', f'{usl:,.2f} Å')
        c.metric('가정 기반 Cpk', f'{min(cpu, cpl):.3f}')

        fig, ax = plt.subplots(figsize=(9, 2.4))
        ax.axvspan(lsl, usl, color='seagreen', alpha=0.08)
        ax.axvline(lsl, color='tab:blue', linestyle='--', label='LSL')
        ax.axvline(usl, color='tab:red', linestyle='--', label='USL')
        ax.axvline(target, color='gray', linestyle=':', label='Target')
        ax.errorbar(
            mean, 0, xerr=3 * sigma, fmt='o',
            color='black', capsize=5, label='Predicted mean ± 3 assumed sigma'
        )
        ax.set_xlabel('Wafer mean thickness (Å)')
        ax.set_yticks([])
        ax.legend(fontsize=8)
        fig.tight_layout()
        show_plot(fig)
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
        ax.axhline(lsl, color='tab:blue', linestyle='--',
                   label=f'LSL {lsl:,.1f} Å')
        ax.axhline(usl, color='tab:red', linestyle='--',
                   label=f'USL {usl:,.1f} Å')
        ax.axhline(target, color='gray', linestyle=':',
                   label=f'Target {target:,.1f} Å')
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
            model_page(table)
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
