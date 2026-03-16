from __future__ import annotations

import math
import os
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


EXPECTED_DT_COLS = [
    'Data Referência', 'Inicio Calendario', 'Log In', 'Fim Calendario', 'Log Off',
    '1º Login', 'Inicio Intervalo', 'Fim Intervalo', 'Despachada', 'A_Caminho',
    'No_Local', 'Liberada', 'Hora 1º Deslocamento', 'Hora 1º Despacho',
    'Hora Ultima Ordem', '1º Desloc', '1º Despacho', 'Log In Corrigido',
    'Log Off Corrigido', '1º Login Corrigido'
]

NUMERIC_CANDIDATES = [
    'TL Ordem', 'TR Ordem', 'HT Ordem', 'TR Ordem Imp SS', 'tempo_padrao',
    'Conta Task Time tr', 'Conta task Time TL', 'Qtd Equipes OS', 'HT total',
    'HL TOTAL', 'TR TOTAL', 'TL TOTAL', 'HP Ordem', 'Qtd Serviços',
    'Qtd Deslocamentos', 'Soma De Desl/Ativ', 'Task Time Total TR',
    'Task Time Total TL', 'Média Qtd Serviços', 'TR Ordem Imp SS equipe',
    'HP Total', 'HD Total', 'Retorno a base', 'AtuaçãoHD', 'Horas Extras',
    'Intervalo', 'Semana', 'Ano'
]


@dataclass
class ReportArtifacts:
    pdf_path: str
    chart_paths: List[str]
    summary_df: pd.DataFrame
    order_df: pd.DataFrame
    kpis: Dict[str, float]
    executive_summary: List[str]
    top_deviations_df: pd.DataFrame
    observations_df: pd.DataFrame


class InsightAgent:
    """Agente interpretativo local (heurístico) para gerar observações automaticamente.

    A ideia é manter uma camada 'agent-like' capaz de raciocinar sobre o contexto do dia,
    classificar desvios e redigir comentários naturais sem depender de API externa.
    """

    def build_observation(self, row: pd.Series, benchmarks: Dict[str, float]) -> str:
        notes: List[str] = []

        if row.get('ociosidade_min', 0) >= benchmarks['idle_high']:
            notes.append('ociosidade alta para o padrão do dia')
        elif row.get('ociosidade_min', 0) <= benchmarks['idle_low']:
            notes.append('boa ocupação ao longo da jornada')

        if row.get('produtividade_hora', 0) >= benchmarks['prod_high']:
            notes.append('produtividade acima da média da base')
        elif row.get('produtividade_hora', 0) <= benchmarks['prod_low']:
            notes.append('ritmo de atendimento abaixo da média')

        if row.get('tme_medio', 0) >= benchmarks['tme_high']:
            notes.append('tempo médio de execução elevado')

        if row.get('tmd_medio', 0) >= benchmarks['tmd_high']:
            notes.append('deslocamento médio acima do esperado')

        if row.get('retorno_base_min', 0) >= benchmarks['base_high']:
            notes.append('retorno à base consumindo parcela relevante da jornada')

        desvio = str(row.get('Desvios', '') or '').strip()
        if desvio and desvio.lower() not in {'nan', 'em ordem'}:
            notes.append(f'desvio operacional identificado: {desvio.lower()}')

        if row.get('intervalo_min', 0) == 0:
            notes.append('turno sem intervalo registrado')

        if row.get('qtd_servicos', 0) >= benchmarks['service_high'] and row.get('ociosidade_min', 0) <= benchmarks['idle_mid']:
            notes.append('boa conversão de jornada em serviço executado')

        if not notes:
            notes.append('comportamento estável, sem sinais fortes de desvio no recorte analisado')

        text = '; '.join(dict.fromkeys(notes))
        return text[:1].upper() + text[1:] + '.'

    def executive_summary(
        self,
        kpis: Dict[str, float],
        summary_df: pd.DataFrame,
        top_deviations_df: pd.DataFrame,
        deviation_counts: pd.Series,
    ) -> List[str]:
        bullets: List[str] = []

        bullets.append(
            f"A base consolidou {int(kpis['total_equipes'])} equipes, {int(kpis['total_servicos'])} serviços e média de {kpis['media_servicos_equipe']:.2f} serviços por equipe."
        )

        top_team = summary_df.sort_values('produtividade_hora', ascending=False).iloc[0]
        bullets.append(
            f"Destaque positivo para {top_team['Equipe']}, com {int(top_team['qtd_servicos'])} serviços e produtividade de {top_team['produtividade_hora']:.2f} serviços/h útil."
        )

        idle_team = summary_df.sort_values('ociosidade_min', ascending=False).iloc[0]
        bullets.append(
            f"Maior atenção em {idle_team['Equipe']}, que acumulou {idle_team['ociosidade_min']:.0f} min de ociosidade estimada e score de desvio {idle_team['score_desvio']:.1f}."
        )

        main_deviation = deviation_counts.index[0] if not deviation_counts.empty else 'Sem desvio relevante'
        main_deviation_count = int(deviation_counts.iloc[0]) if not deviation_counts.empty else 0
        bullets.append(
            f"O desvio mais recorrente foi '{main_deviation}', aparecendo em {main_deviation_count} equipe(s) no dia."
        )

        bullets.append(
            f"TME médio de {kpis['tme_medio']:.1f} min, TMD médio de {kpis['tmd_medio']:.1f} min e ociosidade média de {kpis['ociosidade_media']:.1f} min por equipe."
        )

        return bullets


def _try_read_csv(path: str) -> pd.DataFrame:
    encodings = ['utf-8', 'utf-8-sig', 'latin1', 'utf-16']
    seps = ['\t', ';', ',']
    last_error = None
    best_df = None
    best_score = -1
    expected = {'Data Referência', 'Equipe', 'Nr_Ordem', 'TR Ordem', 'TL Ordem'}

    for enc in encodings:
        for sep in seps:
            try:
                df = pd.read_csv(path, encoding=enc, sep=sep)
                cols = {str(c).strip() for c in df.columns}
                score = len(expected & cols) * 100 + df.shape[1]
                if score > best_score:
                    best_df = df
                    best_score = score
                if {'Data Referência', 'Equipe'} <= cols:
                    return df
            except Exception as exc:  # pragma: no cover - best effort parsing
                last_error = exc

    if best_df is not None:
        return best_df
    raise ValueError(f'Não foi possível ler o arquivo CSV: {last_error}')


def read_input_file(path: str) -> pd.DataFrame:
    ext = Path(path).suffix.lower()
    if ext in {'.xlsx', '.xls'}:
        return pd.read_excel(path)
    if ext == '.csv' or not ext:
        return _try_read_csv(path)
    raise ValueError('Formato não suportado. Envie CSV ou Excel (.xlsx/.xls).')


def to_float_br(value) -> float:
    if pd.isna(value):
        return np.nan
    if isinstance(value, (int, float, np.number)):
        return float(value)
    text = str(value).strip()
    if not text or text.lower() == 'nan':
        return np.nan
    text = text.replace('.', '').replace(',', '.')
    try:
        return float(text)
    except ValueError:
        return np.nan


def format_minutes(value: float) -> str:
    if pd.isna(value):
        return '-'
    value = max(float(value), 0)
    hours = int(value // 60)
    minutes = int(round(value % 60))
    return f'{hours:02d}:{minutes:02d}'


def clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]

    for col in NUMERIC_CANDIDATES:
        if col in df.columns:
            df[col] = df[col].apply(to_float_br)

    for col in EXPECTED_DT_COLS:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], dayfirst=True, errors='coerce')

    if 'Data Referência' in df.columns:
        df['Data Referência'] = pd.to_datetime(df['Data Referência'], dayfirst=True, errors='coerce')

    return df


def build_summary(df: pd.DataFrame, work_source: str = 'auto') -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, float], pd.Series]:
    raw = clean_dataframe(df)
    order_df = raw.copy()

    keys = [c for c in ['Data Referência', 'Equipe'] if c in raw.columns]
    if len(keys) < 2:
        raise ValueError('A base precisa conter ao menos as colunas Data Referência e Equipe.')

    team_daily = raw.drop_duplicates(subset=keys).copy()

    work_col = None
    if work_source == 'auto':
        for candidate in ['HT total', 'HP Total']:
            if candidate in team_daily.columns:
                work_col = candidate
                break
    elif work_source in team_daily.columns:
        work_col = work_source

    if not work_col:
        raise ValueError('Não encontrei HT total nem HP Total para calcular ocupação/ociosidade.')

    agg_map = {}
    for col in ['TL Ordem', 'TR Ordem', 'HT Ordem']:
        if col in order_df.columns:
            agg_map[col] = 'mean'
    if 'Nr_Ordem' in order_df.columns:
        agg_map['Nr_Ordem'] = pd.Series.nunique

    grouped = order_df.groupby(keys, dropna=False).agg(agg_map).reset_index() if agg_map else team_daily[keys].copy()
    grouped = grouped.rename(columns={
        'TL Ordem': 'tmd_medio',
        'TR Ordem': 'tme_medio',
        'HT Ordem': 'ht_ordem_medio',
        'Nr_Ordem': 'qtd_ordens_unicas',
    })

    summary = team_daily.merge(grouped, on=keys, how='left')

    summary['qtd_servicos'] = summary['Qtd Serviços'] if 'Qtd Serviços' in summary.columns else summary.get('qtd_ordens_unicas', 0)
    summary['qtd_servicos'] = summary['qtd_servicos'].fillna(summary.get('qtd_ordens_unicas', 0)).fillna(0)

    summary['work_minutes'] = summary[work_col].fillna(0)
    summary['hd_total_min'] = summary['HD Total'].fillna(0) if 'HD Total' in summary.columns else 0
    summary['intervalo_min'] = summary['Intervalo'].fillna(0) if 'Intervalo' in summary.columns else 0
    summary['retorno_base_min'] = summary['Retorno a base'].fillna(0) if 'Retorno a base' in summary.columns else 0

    summary['ociosidade_min'] = (
        summary['hd_total_min'] - summary['work_minutes'] - summary['intervalo_min'] - summary['retorno_base_min']
    ).clip(lower=0)

    useful_hours = (summary['hd_total_min'] - summary['intervalo_min']).clip(lower=1) / 60.0
    summary['produtividade_hora'] = summary['qtd_servicos'] / useful_hours
    summary['ocupacao_pct'] = np.where(summary['hd_total_min'] > 0, (summary['work_minutes'] / summary['hd_total_min']) * 100, 0)

    # Score composto para ranquear desvios.
    for col in ['ociosidade_min', 'tme_medio', 'tmd_medio', 'retorno_base_min']:
        if col not in summary.columns:
            summary[col] = 0

    score = (
        _zscore(summary['ociosidade_min']) * 1.4
        + _zscore(summary['tme_medio']) * 0.9
        + _zscore(summary['tmd_medio']) * 0.8
        + _zscore(summary['retorno_base_min']) * 0.7
        + _zscore(summary['qtd_servicos'].max() - summary['qtd_servicos']) * 1.0
    )

    desvio_penalty = summary.get('Desvios', pd.Series([''] * len(summary))).fillna('').astype(str).str.lower().map(
        lambda x: 0 if x in {'', 'nan', 'em ordem'} else 1.2
    )
    summary['score_desvio'] = (score + desvio_penalty).round(2)

    deviation_counts = summary.get('Desvios', pd.Series(dtype='object')).fillna('Sem informação').value_counts()

    kpis = {
        'total_equipes': float(summary['Equipe'].nunique()),
        'total_servicos': float(summary['qtd_servicos'].sum()),
        'media_servicos_equipe': float(summary['qtd_servicos'].mean()),
        'tme_medio': float(summary['tme_medio'].mean()),
        'tmd_medio': float(summary['tmd_medio'].mean()),
        'ociosidade_media': float(summary['ociosidade_min'].mean()),
        'ocupacao_media': float(summary['ocupacao_pct'].mean()),
        'trabalho_medio': float(summary['work_minutes'].mean()),
    }

    return summary, order_df, kpis, deviation_counts


def _zscore(series: pd.Series) -> pd.Series:
    series = pd.to_numeric(series, errors='coerce').fillna(0)
    std = float(series.std(ddof=0))
    if std == 0:
        return pd.Series(np.zeros(len(series)), index=series.index)
    return (series - float(series.mean())) / std


def build_benchmarks(summary_df: pd.DataFrame) -> Dict[str, float]:
    s = summary_df
    return {
        'idle_high': float(s['ociosidade_min'].quantile(0.75)),
        'idle_mid': float(s['ociosidade_min'].median()),
        'idle_low': float(s['ociosidade_min'].quantile(0.25)),
        'prod_high': float(s['produtividade_hora'].quantile(0.75)),
        'prod_low': float(s['produtividade_hora'].quantile(0.25)),
        'tme_high': float(s['tme_medio'].quantile(0.75)),
        'tmd_high': float(s['tmd_medio'].quantile(0.75)),
        'base_high': float(s['retorno_base_min'].quantile(0.75)),
        'service_high': float(s['qtd_servicos'].quantile(0.75)),
    }


def build_observations(summary_df: pd.DataFrame, agent: Optional[InsightAgent] = None) -> pd.DataFrame:
    agent = agent or InsightAgent()
    summary_df = summary_df.copy()
    benchmarks = build_benchmarks(summary_df)
    summary_df['observacao'] = summary_df.apply(lambda row: agent.build_observation(row, benchmarks), axis=1)
    return summary_df


def top_deviations(summary_df: pd.DataFrame, limit: int = 10) -> pd.DataFrame:
    cols = [
        'Equipe', 'qtd_servicos', 'produtividade_hora', 'tme_medio', 'tmd_medio',
        'ociosidade_min', 'retorno_base_min', 'Desvios', 'score_desvio', 'observacao'
    ]
    existing = [c for c in cols if c in summary_df.columns]
    return summary_df.sort_values('score_desvio', ascending=False)[existing].head(limit).copy()


def create_charts(summary_df: pd.DataFrame, out_dir: str) -> List[str]:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    chart_paths: List[str] = []

    def save_current(fig_name: str):
        path = str(Path(out_dir) / fig_name)
        plt.tight_layout()
        plt.savefig(path, dpi=180, bbox_inches='tight')
        plt.close()
        chart_paths.append(path)

    top_prod = summary_df.sort_values('qtd_servicos', ascending=False).head(10)
    plt.figure(figsize=(10, 5))
    plt.bar(top_prod['Equipe'], top_prod['qtd_servicos'])
    plt.title('Top 10 equipes por quantidade de serviços')
    plt.ylabel('Serviços')
    plt.xticks(rotation=45, ha='right')
    save_current('chart_top_servicos.png')

    top_idle = summary_df.sort_values('ociosidade_min', ascending=False).head(10)
    plt.figure(figsize=(10, 5))
    plt.bar(top_idle['Equipe'], top_idle['ociosidade_min'])
    plt.title('Top 10 equipes por ociosidade estimada')
    plt.ylabel('Minutos')
    plt.xticks(rotation=45, ha='right')
    save_current('chart_ociosidade.png')

    plt.figure(figsize=(8, 5))
    plt.scatter(summary_df['qtd_servicos'], summary_df['ociosidade_min'])
    for _, row in summary_df.nlargest(6, 'score_desvio').iterrows():
        plt.annotate(row['Equipe'], (row['qtd_servicos'], row['ociosidade_min']), fontsize=8)
    plt.title('Relação entre serviços executados e ociosidade')
    plt.xlabel('Quantidade de serviços')
    plt.ylabel('Ociosidade (min)')
    save_current('chart_scatter_servicos_ociosidade.png')

    return chart_paths


def _build_styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name='TitleCustom',
        parent=styles['Title'],
        fontName='Helvetica-Bold',
        fontSize=22,
        leading=28,
        textColor=colors.HexColor('#123A6D'),
        alignment=TA_LEFT,
        spaceAfter=8,
    ))
    styles.add(ParagraphStyle(
        name='SubtitleCustom',
        parent=styles['BodyText'],
        fontName='Helvetica',
        fontSize=10,
        leading=14,
        textColor=colors.HexColor('#5B6573'),
        spaceAfter=16,
    ))
    styles.add(ParagraphStyle(
        name='SectionCustom',
        parent=styles['Heading2'],
        fontName='Helvetica-Bold',
        fontSize=14,
        leading=18,
        textColor=colors.HexColor('#0F2747'),
        spaceBefore=12,
        spaceAfter=10,
    ))
    styles.add(ParagraphStyle(
        name='BulletCustom',
        parent=styles['BodyText'],
        fontName='Helvetica',
        fontSize=10,
        leading=14,
        spaceAfter=6,
    ))
    styles.add(ParagraphStyle(
        name='SmallCustom',
        parent=styles['BodyText'],
        fontName='Helvetica',
        fontSize=9,
        leading=12,
        textColor=colors.HexColor('#4B5563'),
    ))
    return styles


def _kpi_table(kpis: Dict[str, float], styles) -> Table:
    data = [
        ['KPI', 'Valor'],
        ['Total de equipes', f"{int(kpis['total_equipes'])}"],
        ['Total de serviços', f"{int(kpis['total_servicos'])}"],
        ['Média de serviços por equipe', f"{kpis['media_servicos_equipe']:.2f}"],
        ['TME médio', format_minutes(kpis['tme_medio'])],
        ['TMD médio', format_minutes(kpis['tmd_medio'])],
        ['Ociosidade média', format_minutes(kpis['ociosidade_media'])],
        ['Ocupação média', f"{kpis['ocupacao_media']:.1f}%"],
    ]
    table = Table(data, colWidths=[9 * cm, 5 * cm], hAlign='LEFT')
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#123A6D')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('LEADING', (0, 0), (-1, -1), 13),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.whitesmoke, colors.HexColor('#EAF0F8')]),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#CBD5E1')),
        ('BOX', (0, 0), (-1, -1), 0.7, colors.HexColor('#94A3B8')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    return table


def _df_to_table(df: pd.DataFrame, widths: List[float], max_rows: int = 10) -> Table:
    display_df = df.head(max_rows).copy()
    for col in display_df.columns:
        col_key = str(col).strip().lower()
        if any(token in col_key for token in ['ociosidade', 'tme', 'tmd', 'ret.', 'retorno']):
            display_df[col] = display_df[col].apply(lambda x: format_minutes(x) if pd.notna(x) else '-')
        elif any(token in col_key for token in ['prod./h', 'produtividade']):
            display_df[col] = display_df[col].apply(lambda x: f'{x:.2f}' if pd.notna(x) else '-')
        elif 'score' in col_key:
            display_df[col] = display_df[col].apply(lambda x: f'{x:.2f}' if pd.notna(x) else '-')
        elif col_key.startswith('servi') or col_key == 'serviços':
            display_df[col] = display_df[col].apply(lambda x: f'{float(x):.0f}' if pd.notna(x) and str(x) != '-' else '-')
        else:
            display_df[col] = display_df[col].fillna('-').astype(str)

    wrapped = [list(display_df.columns)]
    for _, row in display_df.iterrows():
        wrapped.append([Paragraph(textwrap.fill(str(v), 42), _build_styles()['SmallCustom']) for v in row.tolist()])

    table = Table(wrapped, colWidths=widths, repeatRows=1, hAlign='LEFT')
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#163B69')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 9),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#D1D5DB')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    return table


def generate_pdf_report(
    input_path: str,
    output_pdf: str,
    charts_dir: Optional[str] = None,
    work_source: str = 'auto',
    top_n: int = 10,
) -> ReportArtifacts:
    df = read_input_file(input_path)
    summary_df, order_df, kpis, deviation_counts = build_summary(df, work_source=work_source)
    summary_df = build_observations(summary_df)
    agent = InsightAgent()
    executive_summary = agent.executive_summary(kpis, summary_df, summary_df, deviation_counts)
    top_deviations_df = top_deviations(summary_df, limit=top_n)
    observations_df = summary_df.sort_values('score_desvio', ascending=False)[['Equipe', 'qtd_servicos', 'ociosidade_min', 'produtividade_hora', 'Desvios', 'observacao']].head(top_n).copy()

    charts_dir = charts_dir or str(Path(output_pdf).with_suffix('')) + '_charts'
    chart_paths = create_charts(summary_df, charts_dir)

    styles = _build_styles()
    Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        output_pdf,
        pagesize=A4,
        rightMargin=1.6 * cm,
        leftMargin=1.8 * cm,
        topMargin=1.4 * cm,
        bottomMargin=1.2 * cm,
    )

    period_label = '-'
    if 'Data Referência' in summary_df.columns and summary_df['Data Referência'].notna().any():
        dmin = summary_df['Data Referência'].min()
        dmax = summary_df['Data Referência'].max()
        if pd.notna(dmin) and pd.notna(dmax):
            period_label = dmin.strftime('%d/%m/%Y') if dmin == dmax else f"{dmin.strftime('%d/%m/%Y')} a {dmax.strftime('%d/%m/%Y')}"

    story = []
    story.append(Paragraph('Relatório Automático de Produtividade e Desvios', styles['TitleCustom']))
    story.append(Paragraph(
        f"Documento gerado automaticamente a partir da base operacional. Período analisado: <b>{period_label}</b>.",
        styles['SubtitleCustom'],
    ))

    story.append(Paragraph('Resumo executivo', styles['SectionCustom']))
    for bullet in executive_summary:
        story.append(Paragraph(f"• {bullet}", styles['BulletCustom']))
    story.append(Spacer(1, 10))

    story.append(Paragraph('KPIs consolidados', styles['SectionCustom']))
    story.append(_kpi_table(kpis, styles))
    story.append(Spacer(1, 14))

    story.append(Paragraph('Equipes com maior desvio', styles['SectionCustom']))
    compact_top = top_deviations_df[[
        'Equipe', 'qtd_servicos', 'produtividade_hora', 'ociosidade_min', 'Desvios', 'score_desvio'
    ]].rename(columns={
        'qtd_servicos': 'Serviços',
        'produtividade_hora': 'Prod./h',
        'ociosidade_min': 'Ociosidade',
        'score_desvio': 'Score',
    })
    story.append(_df_to_table(
        compact_top,
        widths=[3.0*cm, 1.6*cm, 2.0*cm, 2.1*cm, 4.5*cm, 1.8*cm],
        max_rows=top_n,
    ))
    story.append(Spacer(1, 14))

    story.append(Paragraph('Gráficos', styles['SectionCustom']))
    for chart_path in chart_paths[:2]:
        story.append(Image(chart_path, width=16.2 * cm, height=8.2 * cm))
        story.append(Spacer(1, 10))
    if len(chart_paths) > 2:
        story.append(Image(chart_paths[2], width=14.5 * cm, height=8.8 * cm))
        story.append(Spacer(1, 10))

    story.append(PageBreak())
    story.append(Paragraph('Observações automáticas por equipe', styles['SectionCustom']))
    story.append(_df_to_table(
        observations_df.rename(columns={
            'qtd_servicos': 'Serviços',
            'ociosidade_min': 'Ociosidade',
            'produtividade_hora': 'Prod./h',
            'observacao': 'Observação automática',
        }),
        widths=[2.8*cm, 1.5*cm, 1.9*cm, 1.8*cm, 2.7*cm, 5.0*cm],
        max_rows=top_n,
    ))

    def add_page(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(colors.HexColor('#64748B'))
        canvas.drawRightString(A4[0] - 1.6 * cm, 0.8 * cm, f'Página {doc.page}')
        canvas.drawString(1.8 * cm, 0.8 * cm, 'Relatório gerado por sistema automático de análise')
        canvas.restoreState()

    doc.build(story, onFirstPage=add_page, onLaterPages=add_page)

    return ReportArtifacts(
        pdf_path=output_pdf,
        chart_paths=chart_paths,
        summary_df=summary_df,
        order_df=order_df,
        kpis=kpis,
        executive_summary=executive_summary,
        top_deviations_df=top_deviations_df,
        observations_df=observations_df,
    )
