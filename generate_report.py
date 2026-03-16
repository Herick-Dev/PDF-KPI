from __future__ import annotations

import argparse
from pathlib import Path

from report_engine import generate_pdf_report


def main():
    parser = argparse.ArgumentParser(description='Gera relatório PDF a partir de base diária.')
    parser.add_argument('input_file', help='Caminho do CSV ou Excel de entrada')
    parser.add_argument('--output', default='relatorio_automatico.pdf', help='PDF de saída')
    parser.add_argument('--work-source', default='auto', choices=['auto', 'HT total', 'HP Total'])
    parser.add_argument('--top-n', type=int, default=10)
    args = parser.parse_args()

    output_path = Path(args.output)
    charts_dir = output_path.with_suffix('').as_posix() + '_charts'

    artifacts = generate_pdf_report(
        input_path=args.input_file,
        output_pdf=str(output_path),
        charts_dir=charts_dir,
        work_source=args.work_source,
        top_n=args.top_n,
    )

    print(f'Relatório gerado em: {artifacts.pdf_path}')
    print(f'Gráficos salvos em: {charts_dir}')


if __name__ == '__main__':
    main()
