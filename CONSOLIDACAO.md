# Consolidação P0/P1 do VibeGuard

A referência inicial foi o commit `ba0a332`. O commit `10e934f` preserva a primeira validação local em Linux.
A aprovação multiplataforma depende da execução nativa dos workflows no Windows e no macOS.

## Política de auditoria

| Comando ou evento | Fonte analisada | Referência |
|---|---|---|
| `check` | Diretório de trabalho | Baseline local |
| `check --diff` | Conteúdo local dos caminhos alterados, inclusive não rastreados | Baseline local |
| `check --staged` | Exportação temporária do índice, incluindo configuração e manifestos | Baseline do HEAD. Na primeira inclusão, usa a do índice |
| Pull request no workflow deste projeto | Checkout do evento | Baseline do commit de destino, extraída pelo Git |
| Push no workflow deste projeto | Checkout do evento | Baseline versionada nesse checkout |
| CI de release | Pacote ou checkout em revisão | Forneça explicitamente uma referência revisada com `ci --require-baseline --baseline CAMINHO` |

O modo staged verifica também se a baseline candidata remove ou altera contratos
públicos aprovados. A remoção da própria referência é bloqueada. Uma mudança
incompatível intencional requer revisão da política de referência. Um arquivo
de baseline apenas local não participa da análise do índice.

A Action oferece o parâmetro `require-baseline`, opcional por padrão e habilitado
no workflow deste repositório. A referência padrão ausente permite verificações
intrínsecas em projetos novos quando a opção está desligada. Referências inválidas
ou caminhos personalizados indisponíveis geram erro.

## Como interpretar o JSON

| Estado | Significado |
|---|---|
| PASS | Análise concluída sem achados no escopo |
| WARNING | Apenas avisos |
| FAIL | Violação bloqueadora |
| ERROR | Erro operacional ou configuração inválida |
| INCOMPLETE | Uma regra explícita não pôde ser aplicada a uma linguagem selecionada |
| SKIPPED | Escopo incremental vazio após consulta válida |

`check` retorna 1 para FAIL, ERROR e INCOMPLETE. A opção de CI
`--no-fail-on-drift` permite saída zero em FAIL somente se todos os bloqueadores tiverem
categoria `api_breakage` e severidade `error`. O JSON conserva FAIL e os
achados. Qualquer outro erro ou achado crítico, mesmo misturado com deriva,
continua bloqueando, assim como ERROR e INCOMPLETE. Em modo JSON, consuma o documento
da saída padrão e mantenha diagnósticos separados.

Em `coverage`, `discovered` conta entradas de arquivos nos diretórios visitados.
Diretórios ignorados são podados. `ignored` conta arquivos visitados fora da
proteção. O filtro incremental pode selecionar arquivos sem parser aplicável
ao projeto, arquivos ignorados ou já removidos. Por isso `selected` pode exceder
`analyzed`. `public_contracts_checked` conta contratos históricos públicos no
escopo, incluindo os de arquivos removidos. Falhas operacionais podem fornecer
apenas contadores parciais.

As regras aceitas são `forbidden_import` com lista não vazia `forbidden`,
`max_lines` com limite padrão 200 e `max_complexity` com limite padrão 15.
Restrinja a última a Python. Tipos sem executor, inclusive `security`,
`immutability` e `pure_function`, são rejeitados. As verificações intrínsecas
de credenciais e chamadas perigosas continuam independentes.

## MCP

O servidor aceita a raiz inicial e as raízes adicionais exatas fornecidas pelo
host com `--allow-root`. A CLI e o servidor Python habilitam apenas as cinco consultas por padrão.
`--read-only` mantém esse modo explicitamente. O host pode conceder
`--allow-write baseline` e `--allow-write checkpoint` separadamente ou juntos.
Checkpoints e restaurações precisam de autorização na raiz do repositório.

Ao incorporar `MCPServer`, forneça `allowed_roots` e `permissions` com os
nomes das operações de escrita autorizadas. A omissão ou coleção vazia desativa
escritas. Rewind exige `vibeguard_rewind` em `permissions` e também que o host forneça `approve_rewind(root, args)`
e confirme aquela operação com retorno booleano verdadeiro. A CLI stdio
comum não fornece esse callback e recusa restauração via MCP. O argumento
enviado por um agente não serve de aprovação. O Rewind pela CLI continua disponível.

O instalador mantém uma cópia .bak ao alterar um JSON existente, valida
a estrutura e usa substituição atômica. Proteja os backups como o arquivo
original. A política local de caminhos não substitui isolamento pelo sistema
operacional, especialmente em diretórios modificados simultaneamente.

## Migração e evidências do commit 10e934f

O esquema 2 utiliza chaves relativas POSIX e preserva barras invertidas
literais no POSIX. A leitura legada interpreta separadores Windows. Colisões
ou um caminho literal existente ambíguo exigem revisão. O scanner rejeita
links em arquivos protegidos e diretórios percorridos. O Rewind mantém o
tratamento próprio para preservar links em checkpoints.

| Medição | Inicial | Final |
|---|---:|---:|
| Arquivos na baseline | 24 | 31 |
| Símbolos | 235 | 299 |
| Contratos públicos | 146 | 169 |
| Testes aprovados | 267 | 287 |
| Cobertura combinada Python com ramificações | 84,3% | 84,7% |

O histórico do Git preserva a referência inicial. A comparação por caminho,
nome, tipo, visibilidade e parâmetros preservou os 146 contratos públicos,
com 23 adições, zero remoções, zero alterações detectáveis e zero colisões.
A referência antiga não registrava todos os campos de assincronicidade,
retorno e parâmetros detalhados. Esses campos passam a ter referência agora.
Todos os 31 arquivos protegidos foram incluídos. Os sete caminhos adicionados
são os módulos analyzer_utils, drift_serialization, evaluation, parser_utils,
rewind_cli, rewind_support e mcp_policy.

No Linux, Python 3.12.14 e Node 24.22.3, os 287 testes passaram sem skips.
Dos 11 primeiros testes novos, nove falharam antes das correções. A suíte nova
tem 20 testes. Três testes existentes foram adaptados para versionar a referência
de exclusão, confirmar a restauração pelo host e testar serialização inválida
usando uma regra reconhecida. A compilação Python, a sintaxe dos dois arquivos
JavaScript e git diff --check passaram. O wheel instalado em ambiente limpo
passou no pip check e na auditoria obrigatória com os quatro recursos da UI.
Em um repositório temporário com as alterações no índice, a análise completa
verificou 31 arquivos e as duas incrementais verificaram 14 cada, sem achados.

A matriz de CI inclui Linux, Windows e macOS. Na referência inicial, a execução em runners remotos,
a postagem em PR e a publicação não foram realizadas. O filtro de branch já
incluía main. As melhorias P2 de parsers e desempenho continuam fora desta etapa.

## Revisão antes da validação nativa

A revisão posterior a `10e934f` mantém os 169 contratos públicos. Os seis
testes adicionais verificam permissões padrão, concessões individuais, aprovação
do Rewind, bloqueios mistos, erros operacionais e seleção da referência do PR.
A suíte local passou com 293 testes. Cada runner de portabilidade executa
`python tests/verify_install.py` para instalar o conteúdo do commit em um
ambiente virtual temporário e verificar a CLI e os recursos do painel.
O workflow do PR verifica o identificador do blob extraído do commit de destino.

Para encerrar a Etapa 1, valide o commit do PR no Linux, no Windows e no
macOS e confirme o workflow no PR. Mantenha P2 fora desta consolidação.
