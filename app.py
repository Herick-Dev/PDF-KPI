from __future__ import annotations

import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

from report_engine import generate_pdf_report, format_minutes

st.set_page_config(page_title='Gerador Automático de Relatórios PDF', layout='wide')

st.title('📄 Gerador automático de relatórios em PDF')
st.caption('Sistema para ler a base diária, interpretar KPIs e gerar relatório executivo com observações automáticas.')

with st.sidebar:
    st.header('Configurações')
    work_source = st.selectbox(
        'Fonte de horas trabalhadas',
        options=['auto', 'HT total', 'HP Total'],
        index=0,
        help='Em auto, o sistema prioriza HT total e cai para HP Total se necessário.',
    )
    top_n = st.slider('Quantidade de equipes em destaque', 5, 20, 10)

uploaded_file = st.file_uploader('Envie a base diária (CSV ou Excel)', type=['csv', 'xlsx', 'xls'])

if uploaded_file:
    suffix = Path(uploaded_file.name).suffix or '.csv'
    with tempfile.TemporaryDirectory() as tmpdir:
        input_path = Path(tmpdir) / f'base{suffix}'
        input_path.write_bytes(uploaded_file.getbuffer())

        try:
            output_pdf = Path(tmpdir) / 'relatorio_automatico.pdf'
            artifacts = generate_pdf_report(
                input_path=str(input_path),
                output_pdf=str(output_pdf),
                charts_dir=str(Path(tmpdir) / 'charts'),
                work_source=work_source,
                top_n=top_n,
            )

            c1, c2, c3, c4 = st.columns(4)
            c1.metric('Equipes', int(artifacts.kpis['total_equipes']))
            c2.metric('Serviços', int(artifacts.kpis['total_servicos']))
            c3.metric('TME médio', format_minutes(artifacts.kpis['tme_medio']))
            c4.metric('Ociosidade média', format_minutes(artifacts.kpis['ociosidade_media']))

            st.subheader('Resumo executivo')
            for line in artifacts.executive_summary:
                st.write(f'• {line}')

            st.subheader('Equipes com maior desvio')
            st.dataframe(artifacts.top_deviations_df, use_container_width=True)

            st.subheader('Observações automáticas')
            st.dataframe(artifacts.observations_df, use_container_width=True)

            st.subheader('Gráficos')
            cols = st.columns(2)
            for idx, chart in enumerate(artifacts.chart_paths[:2]):
                cols[idx % 2].image(chart, use_container_width=True)
            if len(artifacts.chart_paths) > 2:
                st.image(artifacts.chart_paths[2], use_container_width=True)

            st.download_button(
                '⬇️ Baixar relatório em PDF',
                data=Path(output_pdf).read_bytes(),
                file_name='relatorio_automatico.pdf',
                mime='application/pdf',
            )

        except Exception as exc:
            st.error(f'Erro ao gerar relatório: {exc}')
else:
    st.info('Envie um arquivo para começar.')
