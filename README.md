# Gerador Automático de Relatórios em PDF

Sistema em Python para ler bases operacionais (CSV/Excel), consolidar KPIs, classificar desvios e gerar um relatório executivo em PDF com gráficos e observações automáticas.

## O que o sistema entrega

- resumo executivo automático
- KPIs consolidados
- ranking de equipes com maior desvio
- gráficos prontos no PDF
- observações automáticas em texto por equipe
- app em Streamlit para uso visual
- script CLI para geração direta via terminal

## Estrutura

- `app.py` → interface Streamlit
- `generate_report.py` → geração por linha de comando
- `report_engine.py` → motor de leitura, análise, gráficos e PDF
- `requirements.txt` → dependências

## Como instalar

```bash
pip install -r requirements.txt
```

## Como rodar no Streamlit

```bash
streamlit run app.py
```

## Como gerar direto no terminal

```bash
python generate_report.py "caminho_da_base.csv" --output "relatorio_automatico.pdf"
```

## Lógica do agente interpretativo

O sistema usa um agente local heurístico que:

- separa leitura por ordem e por equipe/dia
- calcula score composto de desvio
- interpreta produtividade, TME, TMD, ociosidade, retorno à base e desvio cadastrado
- gera texto automático em linguagem de relatório

## Fórmula de ociosidade usada

Por padrão:

```text
Ociosidade = HD Total - Horas Trabalhadas - Intervalo - Retorno a base
```

A fonte de horas trabalhadas pode ser configurada para:

- `HT total`
- `HP Total`
- `auto` (prioriza `HT total`)

## Observação

A primeira versão foi pensada para bases como a sua, com colunas do tipo:

- Data Referência
- Equipe
- Nr_Ordem
- TR Ordem
- TL Ordem
- HT total / HP Total
- HD Total
- Retorno a base
- Intervalo
- Qtd Serviços
- Desvios

Caso você queira, a próxima evolução natural é eu adaptar para:

- comentários ainda mais próximos do seu padrão operacional
- logo da empresa no PDF
- filtros por base / tipo de equipe / período
- uso de LLM externo (OpenAI/Ollama) para narrativa mais sofisticada
