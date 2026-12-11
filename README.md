# Coleta, análise e processamento dos dados

## A coleta

Cada view `vw_ciiasaude_v1_*` do banco `unbh-prd-target` foi lida com `SELECT *`: sem join, sem escolher
colunas e sem transformação. O `UNLOAD` do Athena grava o resultado em Parquet no S3, e de lá os arquivos são
baixados com `aws s3 sync`.

```sql
UNLOAD (
  SELECT * FROM "unbh-prd-target"."vw_ciiasaude_v1_utilizacao_requisitante"
  WHERE date_parse(dat_competencia, '%Y-%m-%d %H:%i:%s') >= date('2024-06-01')
    AND date_parse(dat_competencia, '%Y-%m-%d %H:%i:%s') <  date('2024-07-01')
)
TO 's3://<bucket>/export_ciiasaude/requisitante/competencia_mes=2024-06/'
WITH (format = 'PARQUET', compression = 'SNAPPY')
```

O filtro só divide as views grandes em partes:

| View | Como foi exportada |
|---|---|
| requisitante, executante, recebedor | um mês de faturamento (`dat_competencia`) por vez, de jan/2015 a jun/2025 |
| comorbidades | 8 partes (`id_pessoa % 8`) |
| pessoa, endereço, DRG | inteira |

## Como conferir

O notebook `src/analysis/01_inventario_dados.ipynb` conta as linhas baixadas de cada view, mês a mês. Para
comparar com o Athena:

```sql
SELECT date_format(date_parse(dat_competencia, '%Y-%m-%d %H:%i:%s'), '%Y-%m') AS mes, COUNT(*) AS linhas
FROM "unbh-prd-target"."vw_ciiasaude_v1_utilizacao_requisitante"
GROUP BY 1 ORDER BY 1
```

## O processamento

Os arquivos baixados são processados no servidor, em `src/processing`. São três processamentos, com as
mesmas regras de limpeza e de identificação dos pacientes com câncer (pulmão, próstata e colorretal):

| Processamento | Lê | O que gera |
|---|---|---|
| clínico | requisitante; executante só para o CID | os eventos de cada paciente ao longo do tempo |
| custo | requisitante (todas as linhas); executante só para o CID | o custo de cada paciente por dia, mês e ano |
| impacto | custo + recebedor | o custo de cada prestador (profissional e instituição), no geral e na internação |

- **Câncer:** reconhecido pelo DRG (view `drg`) e pelo CID (coluna `id_diag_cid` da requisitante e da
  executante).
- **Grupos de procedimentos:** cada item recebe um grupo (consultas, exames, cirurgias...) a partir da
  descrição. Os grupos são do projeto, não existem nas views.
- **Custo:** `vlr_unid_proced × qtd_producao_item`, corrigido pela inflação (IPCA, base jan/2015). O valor
  original fica em `custo_tabela`. Itens sem valor (-1) ficam fora da soma: nada é estimado.
- **Medicamentos e materiais:** vêm sem valor (-1) na requisitante. Procuramos o custo deles também na
  executante, mas lá também vêm sem valor (`src/analysis/06_preco_executante.ipynb`).

Como rodar: `src/processing/README.md`.

## Onde se encontra cada etapa

| Onde | O que tem |
|---|---|
| `src/extraction/Coleta_Dados_Unimed_BH.ipynb` | a coleta |
| `src/extraction/extra/` | contagens feitas no Athena antes do download, recoleta da executante e a primeira exploração das views |
| `src/analysis/` | inventário, qualidade dos dados, pacientes com câncer, grupos de procedimentos e preço unitário |
| `docs/RELATORIO_COLETA_PROCESSAMENTO.md` | como os dados foram limpos e como os pacientes com câncer foram identificados |
| `src/processing/DADOS_*.md` | o que tem em cada tabela gerada |
| `docs/` | tutoriais de consulta dos dados processados e as tarefas de previsão |
