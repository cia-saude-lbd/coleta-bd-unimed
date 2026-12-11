# Coleta e processamento dos dados (PP1 e PP2)

Antes dos resultados, este relatório mostra de onde vieram os números e o que foi feito com eles. As duas
perguntas de pesquisa usam a mesma base:

- **PP1:** quanto vão custar, mês a mês, os pacientes com câncer de pulmão, próstata ou colorretal?
- **PP2:** qual é o impacto da variação entre prestadores (profissionais e instituições) no custo da
  internação e no acompanhamento anual desses pacientes?

As duas partem da mesma coleta, da mesma limpeza, dos mesmos grupos de procedimentos e das mesmas regras
para reconhecer quem tem câncer. Elas só se separam no fim: a PP1 soma o custo por **paciente**
(processamento de custo) e a PP2 soma o custo por **prestador** (processamento de impacto).

Dois pontos são a base de tudo o que vem depois e têm uma seção cada: **como identificamos quem tem câncer**
(seção 5) e **os grupos de procedimentos** criados pelo projeto (seção 4).

```mermaid
flowchart LR
    A["Data Lake Unimed-BH<br/>7 views de produção<br/>(Athena)"] -->|UNLOAD| B["Bucket S3<br/>Parquet, mês a mês"]
    B -->|aws s3 sync| C["Servidor do projeto<br/>os dados ficam aqui"]
    C --> D["Limpeza dos itens,<br/>grupos de procedimentos<br/>e reconhecimento do câncer"]
    D --> E["PP1 · custo<br/>custo de cada paciente<br/>por dia, mês e ano"]
    D --> F["PP2 · impacto<br/>custo de cada prestador<br/>no geral e na internação"]
```

## 1. De onde vêm os dados

Tudo vem do Data Lake da Unimed-BH, das views de produção preparadas para o projeto (`vw_ciiasaude_v1_*`).
Os atendimentos cobrem os meses de faturamento de jan/2015 a jun/2025.

| View | O que tem | Usada para |
|---|---|---|
| requisitante | cada item cobrado, do ponto de vista do profissional que pediu | o custo da PP1 e o lado "profissional" da PP2 |
| executante | cada item, do ponto de vista de quem fez | só o CID (tem CID em mais linhas) |
| recebedor | cada item, do ponto de vista de quem recebeu o pagamento | o lado "instituição" da PP2 |
| pessoa | cadastro: sexo, nascimento, entrada e saída do plano | idade e perfil do paciente |
| drg | internações classificadas por DRG | reconhecer o câncer em quem internou |
| comorbidades | comorbidades e programas de cuidado | perfil do paciente |
| endereço | endereço | coletada, mas não usada |

As três views de utilização (requisitante, executante e recebedor) descrevem os mesmos atendimentos por três
lados. Por isso elas não somam o mesmo total: o recebedor, por exemplo, não traz o honorário pago direto ao
médico cooperado e cobre cerca de 26% do custo do requisitante.

## 2. Como a coleta foi feita

Os dados saíram do Data Lake por consultas no Athena, foram gravados em Parquet num bucket S3 e baixados
para o servidor do projeto (sumatra), onde ficam. Nada é processado fora do servidor.

1. **Exportar (Athena → S3).** Cada view foi lida inteira, sem filtro de paciente, e gravada em Parquet com
   o comando `UNLOAD`.
    - As views de utilização são grandes: saíram **mês a mês**, uma pasta por mês de faturamento.
    - Comorbidades saiu em fatias por paciente; pessoa, DRG e endereço saíram inteiras.
    - A exportação é retomável: um mês já exportado é pulado. Uma queda no meio não obriga a recomeçar.
2. **Baixar (S3 → servidor).** Os arquivos foram copiados com `aws s3 sync`, que só baixa o que falta.
3. **Conferir.** Uma rodada de teste antiga tinha deixado alguns pedidos com só 10.000 linhas: o recebedor de
   jun, jul e ago/2024 e as views pessoa, DRG e endereço. Eles foram exportados de novo, completos, e
   substituídos no servidor.
4. **Validar.** Antes de baixar, contamos no próprio Athena, ano a ano, os pacientes distintos e as linhas,
   para ter a referência do tamanho da base (seção 9).

**Segurança e privacidade**

- Os dados de pacientes ficam só no servidor. Nenhum dado de paciente vai para o repositório de código.
- Pacientes e prestadores aparecem só por um código numérico. Nos relatórios e nos slides, os prestadores
  são anônimos.
- O endereço e o número de processo judicial (que aparece nos programas de cuidado) não são usados nem
  gravados no processamento.
- O processamento de impacto (PP2) grava só totais por prestador: nenhuma linha de item.
- As credenciais de acesso à AWS ficam num arquivo local, fora do repositório.

## 3. A limpeza dos dados

A limpeza é a mesma no custo (view requisitante) e no impacto (requisitante e recebedor). Ela roda **um mês
de faturamento por vez**, e cada etapa conta quantas linhas tirou. Essas contagens ficam gravadas no
servidor (`qualidade.json` de cada processamento), para conferir o que saiu e por quê.

### 3.1 As linhas

| # | Etapa | O que faz |
|---|---|---|
| 1 | Leitura | todas as linhas do mês de faturamento |
| 2 | Linhas idênticas | linha repetida igual em todas as colunas: fica uma |
| 3 | Paciente inválido | código do paciente vazio, não numérico ou -1 (paciente desconhecido): a linha sai |
| 4 | Data de preenchimento automático | data de atendimento 01/01/1900 ou 31/12/9999: a linha sai |
| 5 | Data ilegível | data que não pode ser lida: a linha sai |
| 6 | Fora do período | atendimento antes de 01/01/2015 ou depois de 31/12/2025: a linha sai |
| 7 | Textos vazios | "NÃO INFORMADO", "NÃO SE APLICA", "NÃO IDENTIFICADO", "NI", "NA" e texto em branco viram vazio; espaços nas pontas saem |

**O que a limpeza não faz,** de propósito:

- **Não junta repetições.** Duas cobranças iguais no mesmo dia (mesmo paciente, guia e procedimento) contam
  duas vezes, porque foram duas cobranças. Só a linha idêntica em todas as colunas, que é cópia, sai.
- **Não remove refaturamento.** O mesmo item faturado em dois meses conta nos dois.
- **Não filtra tipo de item.** Ficam todos: consulta, exame, honorário, serviço, material, medicamento, taxa,
  diária.
- **Não preenche nem estima valor.** Item sem valor fica sem valor (abaixo).

### 3.2 O valor de cada item

| View | Custo do item | Sem valor |
|---|---|---|
| requisitante (custo e profissionais) | o valor de tabela (`vlr_unid_proced`). A view não tem quantidade: cada linha é um item | valor -1 ou 0: o custo fica **vazio**, nunca zero nem negativo |
| recebedor (instituições) | valor de tabela × quantidade (`qtd_producao_item`) | valor -1: o custo fica vazio |

- No recebedor, o **estorno** vem com quantidade negativa. Ele entra com o sinal, descontando o que foi
  cobrado antes. O processamento conta quantos itens e quantos reais são estorno.
- Os itens sem valor não entram nas somas de custo, mas são contados (`n_sem_valor`). Assim dá para saber,
  em cada paciente e mês, quanto do que foi feito não tem valor na base.

### 3.3 O cadastro e o CID

- **Cadastro (pessoa):** a view repete a pessoa como titular e como dependente, e às vezes com várias datas
  de inclusão. Fica a inclusão mais recente, e a titularidade lista todas. Colunas totalmente vazias ou com um
  valor só são removidas (e listadas).
- **CID:** vem da coluna `id_diag_cid` (a `cod_cid` vem vazia) e é padronizado antes de ser usado. Como ele
  é a base para reconhecer o câncer, está explicado na seção 5.2.

## 4. Os grupos de procedimentos

A base tem milhares de códigos de procedimento, e o mesmo exame aparece com descrições diferentes. Para dizer
*em que* o custo de um paciente ou de um prestador é gasto, cada item recebe um **tipo** e cada tipo pertence a
um de **8 grupos**. Os dois são criados pelo projeto a partir da descrição do item na base. Não existem nas
views. As regras são as mesmas no custo (PP1) e no impacto (PP2).

```mermaid
flowchart LR
    A["Item cobrado<br/>descrição, tipo de item<br/>e especialidade"] -->|regras sobre a descrição| B["Tipo<br/>(ex.: tomografia)"]
    B -->|cada tipo tem um grupo| C["Grupo<br/>(ex.: exames de imagem)"]
```

### 4.1 Passo 1: o tipo de cada item

A descrição do procedimento é lida em maiúsculas e sem acento. Ela passa por uma lista de regras, na ordem,
e **a primeira regra que casa dá o tipo**. Cada regra procura palavras ou siglas: TOMOGRAFIA ou TC vira
*tomografia*; HEMOGRAMA vira *hemograma*; PSA ou ANTIGENO PROSTATICO vira *psa*.

A ordem importa, e por isso as regras mais específicas vêm primeiro:

- **Oncologia antes das genéricas:** quimioterapia, radioterapia, anatomopatológico e medicina nuclear são
  procurados antes dos exames comuns.
- **Antibiograma antes da quimioterapia:** a descrição do antibiograma cita "quimioterápicos"
  (antimicrobianos) e, sem essa ordem, viraria quimioterapia.
- **Cintilografia antes de tomografia:** "CINTILOGRAFIA DA TIREOIDE ... 99M TC" é medicina nuclear, não
  tomografia.
- **Exame endoscópico antes da biópsia:** "colonoscopia com biópsia" fica como colonoscopia (o procedimento
  diz mais). A biópsia continua marcada como item oncológico (abaixo).

Três casos têm tratamento próprio:

| Caso | Tipo |
|---|---|
| consulta (pela descrição ou pelo tipo de item CONSULTA) | `consulta: <especialidade de quem pediu>`, por exemplo *consulta: oncologia clínica*. Sem especialidade informada, só *consulta* |
| honorário que nenhuma regra reconhece | *cirurgia e procedimentos*: são quase sempre cirurgias e procedimentos médicos (prostatectomia, colectomia, linfadenectomia, hemodiálise...) |
| qualquer outro item que nenhuma regra reconhece | `outros: <tipo de item>`, por exemplo *outros: material* ou *outros: medicamento* |

Além do tipo, cada item é marcado como **oncológico** ou não. É oncológico quando a descrição fala de
quimioterapia, antineoplásico, radioterapia, braquiterapia, acelerador linear, biópsia, anatomopatológico ou
imuno-histoquímica, ou quando quem pediu é oncologista, cancerologista ou radioterapeuta. Antibiograma e
endoscopia de rotina ("com ou sem biópsia", teste de H. pylori) não contam. O 1º item oncológico é um dos
candidatos à data da sentinela, o 1º evento de câncer na base (seção 5.5).

### 4.2 Passo 2: os 8 grupos

Cada tipo pertence a um grupo:

| Grupo | Tipos que entram |
|---|---|
| consultas ambulatoriais | consulta (de qualquer especialidade), urgência, fisioterapia, psicologia |
| exames laboratoriais | hemograma, glicemia, perfil lipídico, funções renal e hepática, tireoide, eletrólitos, inflamação, coagulação, hemoterapia, cultura, urina, vitaminas e ferro, PSA, marcador tumoral, biópsia, anatomopatológico |
| exames de imagem | tomografia, ressonância, ultrassom, raio-x, mamografia, colonoscopia, endoscopia, broncoscopia |
| procedimentos oncológicos | quimioterapia, radioterapia, medicina nuclear |
| internação | visita hospitalar, intensivista, UTI, diárias |
| cirurgias | cirurgia e procedimentos (os honorários sem outra regra) |
| outros exames | exames do coração (eletrocardiograma, Holter, ergométrico), ecocardiograma, função pulmonar |
| serviços complementares | todo `outros: <tipo de item>`: materiais, medicamentos, taxas e os serviços que não se encaixam acima |

Alguns exemplos do caminho completo:

| Na base | Tipo | Grupo |
|---|---|---|
| uma descrição com TOMOGRAFIA COMPUTADORIZADA | tomografia | exames de imagem |
| CONSULTA EM CONSULTORIO, pedida por um oncologista | consulta: oncologia clínica | consultas ambulatoriais |
| uma descrição com ANTIGENO PROSTATICO (PSA) | psa | exames laboratoriais |
| uma descrição com QUIMIOTERAPIA | quimioterapia | procedimentos oncológicos |
| VISITA HOSPITALAR | internação | internação |
| um honorário de prostatectomia | cirurgia e procedimentos | cirurgias |
| um item do tipo MATERIAL | outros: material | serviços complementares |

**Um item, regra por regra.** Uma colonoscopia com biópsia passa pela lista na ordem até a primeira regra
que casa:

```mermaid
flowchart LR
    A["COLONOSCOPIA<br/>COM BIOPSIA"] --> R1{"ANTIBIOGRAMA?"}
    R1 -->|não| R2{"QUIMIOTERAPIA?"}
    R2 -->|não| R3{"RADIOTERAPIA?"}
    R3 -->|não| R4{"ANATOMOPATOLÓGICO?"}
    R4 -->|não| R5{"CINTILOGRAFIA / PET?"}
    R5 -->|não| R6{"COLONOSCOPIA?"}
    R6 -->|sim: para aqui| T["tipo: colonoscopia<br/>grupo: exames de imagem"]
    A -.->|"à parte: tem BIOPSIA"| O["item oncológico: sim<br/>(candidato à sentinela)"]
```

A regra de BIÓPSIA vem depois e nem é testada: o item fica como colonoscopia. Mas a marca de oncológico é
uma conferência separada, feita em todo item, e a biópsia continua contando para a data da sentinela.

**Mais exemplos, com o porquê.** As descrições abaixo são ilustrativas, escritas no estilo da base:

| Na base (descrição · tipo de item · especialidade de quem pediu) | A regra que casou | Tipo | Grupo | Oncológico? | Por quê |
|---|---|---|---|---|---|
| TC DE TÓRAX · serviço | TC | tomografia | exames de imagem | não | a sigla TC basta |
| US ABDOME TOTAL · serviço | US no início | ultrassom | exames de imagem | não | a base abrevia ultrassom como US |
| CINTILOGRAFIA DA TIREOIDE COM 99M TC · serviço | CINTILOGRAFIA | medicina nuclear | procedimentos oncológicos | não | a regra de cintilografia vem antes: sem isso, "TC" viraria tomografia e "TIREOIDE" viraria exame de tireoide |
| ANTIBIOGRAMA (… QUIMIOTERÁPICOS) · serviço | ANTIBIOGRAMA | cultura | exames laboratoriais | não | é a 1ª regra da lista: "quimioterápicos" aqui são antimicrobianos, não quimioterapia |
| COLONOSCOPIA COM BIÓPSIA · serviço | COLONOSCOPIA | colonoscopia | exames de imagem | **sim** | o exame vem antes da biópsia; a biópsia marca o oncológico |
| ENDOSCOPIA DIGESTIVA ALTA COM OU SEM BIÓPSIA · serviço | ENDOSCOPIA | endoscopia | exames de imagem | não | "com ou sem biópsia" é endoscopia de rotina e não marca oncológico |
| EXAME ANATOMOPATOLÓGICO · serviço | ANATOMOPATOLÓGICO | anatomopatológico | exames laboratoriais | **sim** | é o exame que confirma o câncer na peça ou na biópsia |
| SESSÃO DE QUIMIOTERAPIA · serviço | QUIMIOTERAPIA | quimioterapia | procedimentos oncológicos | **sim** | só o procedimento tem valor; o medicamento vem sem valor |
| ANTÍGENO PROSTÁTICO ESPECÍFICO (PSA) · serviço | ANTÍGENO PROSTÁTICO | psa | exames laboratoriais | não | rastreio e acompanhamento da próstata |
| HEMOGRAMA COMPLETO · serviço | HEMOGRAMA | hemograma | exames laboratoriais | não | exame de rotina |
| ELETROCARDIOGRAMA · serviço | ELETROCARDIOGRAMA | exame cardíaco | outros exames | não | exame funcional do coração |
| CONSULTA EM CONSULTÓRIO · consulta · oncologia clínica | CONSULTA | consulta: oncologia clínica | consultas ambulatoriais | **sim** | a especialidade entra no tipo; quem pediu é oncologista |
| CONSULTA EM CONSULTÓRIO · consulta · não informada | CONSULTA | consulta | consultas ambulatoriais | não | sem especialidade, fica só "consulta" |
| VISITA HOSPITALAR · honorário | VISITA HOSPITALAR | internação | internação | não | o médico vendo o paciente internado |
| PROSTATECTOMIA RADICAL · honorário | nenhuma | cirurgia e procedimentos | cirurgias | não | honorário sem regra é quase sempre cirurgia ou procedimento |
| CATETER… · material | nenhuma | outros: material | serviços complementares | não | material sem regra; vem sem valor na base |
| um medicamento · medicamento | nenhuma | outros: medicamento | serviços complementares | não | medicamento sem regra; vem sem valor na base |

**Dois cuidados na leitura:**

- O grupo diz **o que é** o item, não **onde** foi feito. Uma tomografia feita durante a internação continua
  em *exames de imagem*. Já o recorte de internação da PP2 (seção 7.4) separa os itens pela data, não pelo
  grupo.
- Material, medicamento, taxa e diária vêm sem valor na base (seção 8). Eles contam como itens nos grupos
  *serviços complementares* e *internação*, mas não entram no custo desses grupos. Da quimioterapia, só
  entra no custo o que é cobrado como procedimento, não o medicamento.

A interface do projeto (aba *Grupos de procedimentos*) traz uma conferência desses grupos. Cada código vira
um ponto num mapa, perto dos códigos de descrição parecida, e a cor mostra o grupo dado pelas regras. Assim dá
para ver códigos parecidos que caíram em grupos diferentes.

## 5. Como identificamos quem tem câncer

A base não tem um campo que diga "este paciente tem câncer". O projeto reconhece o câncer de pulmão, próstata
e colorretal por **dois registros de diagnóstico** que aparecem nos atendimentos, o **CID** e o **DRG**. A data
de início, a **sentinela**, é o 1º evento de câncer na base (1º CID ou 1º **item oncológico**), e **não** a data
do diagnóstico (seção 5.5). As regras valem para todos os beneficiários e
são as mesmas na PP1 e na PP2.

```mermaid
flowchart LR
    CID["CID do atendimento<br/>(requisitante e executante)"] --> Q{"tem CID ou DRG<br/>de um dos 3 cânceres?"}
    DRG["DRG da internação"] --> Q
    Q -->|sim| S{"tem data?<br/>1º CID ou<br/>1º item oncológico"}
    Q -->|não| O{"tem item<br/>oncológico?"}
    ONC["1º item oncológico<br/>(seção 4.1)"] --> S
    ONC --> O
    S -->|sim| G1["câncer com sentinela"]
    S -->|não| G2["câncer sem sentinela"]
    O -->|sim| G3["oncológico sem diagnóstico"]
    O -->|não| G4["sem sinal de câncer"]
```

### 5.1 Os três sinais

| Sinal | De onde vem | O que diz | O limite |
|---|---|---|---|
| **CID** | coluna `id_diag_cid` das views requisitante e executante, em todos os meses (a `cod_cid` vem vazia) | **qual** câncer e **quando** (a data do atendimento) | está em só 19% das linhas do requisitante e 41% do executante, quase nunca no ambulatório |
| **DRG** | view drg: a descrição do grupo DRG de cada internação | **qual** câncer, por sistema do corpo | só existe para quem internou; não tem data; é uma aproximação |
| **Item oncológico** | os itens do requisitante (seção 4.1): quimioterapia, radioterapia, biópsia, anatomopatológico, pedido de oncologista... | **quando** começou a investigação ou o tratamento | não diz **qual** câncer |

Nenhum sinal basta sozinho. O CID é o mais preciso, mas falta na maior parte dos atendimentos. O DRG pega
quem internou sem CID registrado. O item oncológico não diz o câncer, mas costuma vir antes ou junto do
diagnóstico, e por isso ajuda a datar.

### 5.2 Pelo CID

Os códigos que contam para cada câncer:

| Câncer | CID | O que é |
|---|---|---|
| pulmão | C34 | neoplasia maligna dos brônquios e pulmões |
| | D02.2 | carcinoma in situ dos brônquios e pulmões |
| | D38.1 | neoplasia de comportamento incerto da traqueia, brônquios e pulmões |
| próstata | C61 | neoplasia maligna da próstata |
| | D07.5 | carcinoma in situ da próstata |
| | D40.0 | neoplasia de comportamento incerto da próstata |
| colorretal | C18 a C21 | neoplasia maligna do cólon, junção retossigmoide, reto e ânus |
| | D01.0 a D01.3 | carcinoma in situ do cólon, junção retossigmoide, reto e ânus |
| | D37.3 a D37.5 | neoplasia de comportamento incerto do apêndice, cólon e reto |

- O CID é padronizado antes da comparação: maiúsculas, sem ponto e sem espaço (C34.9 vira C349). Vazio,
  "NI" e -1 são ignorados.
- Valem o mesmo filtro de paciente válido e o mesmo período da limpeza (seção 3).
- Para cada paciente e cada câncer, fica a **data do 1º atendimento** com aquele CID.
- **Outros cânceres não entram.** Qualquer outro CID de neoplasia (capítulo C e D00 a D48), inclusive
  metástase (C77 a C79), só marca que o paciente tem "outro câncer". Uma metástase no pulmão de um câncer de
  outro órgão, por exemplo, tem CID C78 e não faz o paciente entrar como câncer de pulmão.

### 5.3 Pelo DRG

O DRG classifica a internação pelo sistema do corpo. A descrição do grupo (`dsc_drg_brasil` ou
`dsc_drg_refinado`) conta quando tem **NEOPLASIA** junto com o sistema do câncer:

| Câncer | A descrição tem NEOPLASIA e |
|---|---|
| pulmão | sistema RESPIRATÓRIO |
| próstata | sistema REPRODUTIVO MASCULINO |
| colorretal | sistema DIGESTIVO |

- Descrições com "EXCETO", "NÃO ONCOLÓGICO", "NÃO NEOPLÁSICO" ou "SEM NEOPLASIA" não contam. Por exemplo,
  "DOENÇAS DO FÍGADO EXCETO NEOPLASIA" não é câncer.
- **É uma aproximação.** "Neoplasia do sistema digestivo" inclui estômago, pâncreas e fígado, não só cólon e
  reto. "Reprodutivo masculino" inclui testículo. Um paciente que entra só pelo DRG pode ter outro câncer do
  mesmo sistema.

### 5.4 Juntando os dois: quem tem câncer

- Um paciente tem câncer de pulmão, próstata ou colorretal se tiver **o CID ou o DRG** desse câncer.
- Quem tem os dois conta uma vez só. O processamento guarda de onde veio (`fonte_cancer`: só CID, só DRG ou
  os dois), para cada resultado poder ser conferido só com quem tem CID.
- Um paciente pode ter mais de um dos 3 cânceres. Ele entra em cada um deles e conta uma vez só nos
  "3 cânceres".
- Quem tem CID ou DRG de câncer entra mesmo sem nenhum outro item na base.

### 5.5 A sentinela: o 1º evento de câncer na base, não o diagnóstico

**A sentinela não é a data do diagnóstico.** A base não registra o diagnóstico em si (o laudo, a consulta
em que o paciente soube), só as cobranças. A sentinela é a data do **primeiro evento ligado ao câncer que
aparece na base**: o 1º atendimento com CID de um dos 3 cânceres ou o 1º item oncológico, o que vier antes.
É o marco a partir do qual o paciente passa a ser visto como paciente de câncer nas análises.

- **Quem decide se o paciente tem câncer é o CID ou o DRG** (seção 5.4). A sentinela só diz **desde quando**
  há sinal disso na base.
- No empate entre CID e item oncológico, vale o item, porque ele diz o que foi feito (uma biópsia, uma
  quimioterapia). O processamento guarda a origem da data (CID ou item oncológico) e o item que a deu.
- O DRG não entra na data, porque não tem data.

Por isso a sentinela pode ficar longe do diagnóstico de verdade:

| A sentinela pode vir... | Por quê |
|---|---|
| **antes** do diagnóstico | o 1º evento costuma ser a biópsia ou o exame que levou ao diagnóstico, não o laudo |
| **depois** do diagnóstico | os dados começam em 2015: quem foi diagnosticado antes, antes de entrar no plano ou fora do plano aparece só a partir do 1º evento visto na base |
| **de outro problema** | o 1º item oncológico pode não ter relação com o câncer: uma biópsia de pele anos antes de um câncer de próstata adianta a data |

### 5.6 Os quatro grupos de pacientes

Com os três sinais, cada beneficiário cai em um grupo:

| Grupo | Quem é |
|---|---|
| **câncer com sentinela** | CID ou DRG de um dos 3 cânceres, **com** a data do 1º evento de câncer na base: o público principal |
| **câncer sem sentinela** | DRG de um dos 3 cânceres, mas sem CID de câncer nem item oncológico: tem o câncer, mas não tem data |
| **oncológico sem diagnóstico** | tem item oncológico, mas nem CID nem DRG dos 3 cânceres: outro câncer, ou diagnóstico não registrado |
| **sem sinal de câncer** | nenhum sinal de câncer de pulmão, próstata ou colorretal |

Quatro pacientes de exemplo (ilustrativos, não são pacientes reais):

| Paciente | CID | DRG | 1º item oncológico | Câncer | Sentinela | Grupo |
|---|---|---|---|---|---|---|
| A | C61 em mar/2019 | — | biópsia em fev/2019 | próstata | fev/2019 (item oncológico) | câncer com sentinela |
| B | C34 em 2020 e C61 em 2022 | — | — | pulmão e próstata | 2020 (CID) | câncer com sentinela |
| C | — | neoplasia do sistema digestivo | — | colorretal (pelo DRG) | sem data | câncer sem sentinela |
| D | C50 (mama) | — | quimioterapia em 2021 | nenhum dos 3 | — | oncológico sem diagnóstico |

**Quem entra em cada pergunta:**

| Onde | Quem entra |
|---|---|
| PP2 e o custo por câncer | todos com um dos 3 cânceres: câncer com sentinela e câncer sem sentinela |
| previsão da PP1 | câncer com sentinela, com a sentinela antes da data de corte, no plano até jun/2025 e com pelo menos 24 meses de série |

## 6. PP1: do item ao custo mensal do paciente

- Os itens do mesmo dia somam o custo do dia; os dias somam o mês; os meses somam o ano.
- Os pacientes de cada câncer somam o custo do câncer. Quem tem dois cânceres entra nos dois, mas uma vez só
  nos "3 cânceres".
- Só existem os meses com algum item. Para a série de cada paciente, os outros meses entram com custo zero.
- Como cada item leva o seu grupo (seção 4), o custo do paciente também pode ser separado pelos 8 grupos:
  quanto foi para consultas, exames, cirurgias, internação etc.

A previsão da PP1 usa o **custo mensal de cada paciente**, e o total vem da soma dos pacientes.

## 7. PP2: do item ao custo do prestador

A PP2 parte dos itens já limpos (seção 3) e dos pacientes com câncer reconhecidos na seção 5, mas soma o
custo por **prestador**.

### 7.1 Dois lados do prestador

| Lado | Quem é | De onde vem o custo |
|---|---|---|
| profissional | o médico que pediu o procedimento | view requisitante: o valor de tabela de cada item |
| instituição | quem recebeu o pagamento (hospital, laboratório, clínica) | view recebedor: valor × quantidade, com os estornos descontados |

Os dois lados não somam o mesmo total, então os prestadores são comparados sempre dentro do mesmo lado. O tipo
e a especialidade de cada prestador são os que mais aparecem nos itens dele.

### 7.2 Os filtros a mais

Além da limpeza da seção 3, a comparação entre prestadores usa só:

1. **os pacientes com um dos 3 cânceres** (com ou sem sentinela, seção 5.6);
2. **os itens com valor** (custo diferente de zero; o estorno, negativo, fica);
3. **os itens com prestador identificado** (código do prestador maior que zero).

O que sai em cada filtro é contado: quantos itens e quantos reais ficaram sem prestador, e quantos são
estorno. Parte do custo do requisitante vem sem prestador (por exemplo, um tipo de registro inteiro) e fica
fora da comparação.

### 7.3 Como a internação é reconhecida

A base não tem a data de alta, então a internação é montada pelos dias com cobrança:

1. Ficam os itens do requisitante (com e sem valor) com local de atendimento "internação em hospital".
2. Dias seguidos do mesmo paciente, com no máximo 1 dia sem item entre eles, formam uma internação.
3. A guia (`id_solic`) não é usada para isso: uma guia ambulatorial pode conter uma UTI e viraria uma
   internação longa.

Hospital-dia e internação domiciliar não contam. A mesma internação (a do requisitante) vale para os dois
lados do prestador.

### 7.4 Dois recortes e os totais

- **Geral (manejo anual):** todo o custo dos pacientes com câncer.
- **Internação:** só os itens com data dentro de uma internação do paciente.

Para cada prestador, procedimento e mês, o processamento grava o custo total, os pacientes e os itens. Disso
sai o custo médio por paciente, que se divide em **preço** por item × **itens** por paciente. Cada
procedimento leva o seu grupo (seção 4), e assim dá para ver em que grupos os prestadores diferem.

## 8. O que é preciso saber antes dos resultados

| O que | Por que importa |
|---|---|
| **Material, medicamento, taxa e diária vêm sem valor** (-1 em 100% dessas linhas, nas views requisitante e executante) | o custo é o custo **conhecido**: sobretudo honorários e serviços. Medicamentos (quimioterapia inclusive) e diárias não entram. Só cerca de 41% das cobranças do requisitante têm valor |
| **O preço de cada código é fixo** (a consulta 10101012 vale R$ 113,04 de 2015 a 2025, em qualquer prestador) | quando o custo de um paciente ou prestador muda, é porque mudou **o que foi feito**, não o preço |
| **Jun/2025, o último mês, está incompleto** | as previsões treinam até mai/2025; os "anos" do futuro vão de junho a maio |
| **As datas são de cobrança, não de alta** | a internação é reconstruída pelos dias com item (seção 7.3) |
| **O câncer é reconhecido por CID ou DRG**, e os dois são incompletos (seção 5) | quem tem câncer mas nunca teve o CID registrado nem internou fica fora; o DRG pode incluir outro câncer do mesmo sistema do corpo |
| **A sentinela não é o diagnóstico** (seção 5.5) | é o 1º evento de câncer registrado na base: pode vir antes do diagnóstico (a biópsia), depois (diagnóstico antes de 2015 ou fora do plano) ou ser de outro problema |

Nada disso foi preenchido ou estimado: os itens sem valor ficam fora da soma, e o processamento conta
quantos são.

## 9. O tamanho da base

A base cobre de 1,4 a 1,7 milhão de beneficiários atendidos por ano, em 824 milhões de linhas de jan/2015 a
jun/2025. Os resultados usam só os pacientes com os 3 cânceres.

| Ano | Pacientes (milhões) | Linhas (milhões) |
|---|---|---|
| 2015 | 1,5 | 62 |
| 2016 | 1,4 | 62 |
| 2017 | 1,4 | 64 |
| 2018 | 1,5 | 77 |
| 2019 | 1,5 | 73 |
| 2020 | 1,4 | 69 |
| 2021 | 1,5 | 87 |
| 2022 | 1,6 | 91 |
| 2023 | 1,7 | 90 |
| 2024 | 1,7 | 98 |
| 2025 (só jan–jun) | 1,4 | 50 |

*Contagem feita no Athena antes do download, na view executante, com todos os beneficiários. O número de
pacientes é aproximado (contagem rápida de distintos).*

**Os prestadores da PP2 em 2024** (pacientes com os 3 cânceres, só prestadores com custo):

| Recorte | Profissionais | Custo dos profissionais | Instituições | Custo das instituições |
|---|---|---|---|---|
| geral (manejo anual) | 3.895 | R$ 104,7 mi | 366 | R$ 46,5 mi |
| internação | 486 | R$ 30,3 mi | 98 | R$ 16,1 mi |

**A completar:** quantos pacientes ficaram em cada um dos quatro grupos de pacientes (seção 5.6), quantos
entraram por CID, por DRG e pelos dois (seção 5.4), e quantas linhas cada etapa da limpeza tirou. Os números estão no `manifesto.json` e no `qualidade.json` do custo e do impacto, no
servidor.
