# VibeGuard — Roadmap de engenharia

Este documento registra o estado dos itens P2 em revisão e as próximas lacunas
para uso em projetos maiores. Os PRs listados seguem em rascunho e não alteram
`main` até serem revisados e aprovados.

## Trabalho em revisão

| PR | Área | Escopo e limite conhecido |
|---|---|---|
| [#4](https://github.com/dudualves7845/vibeguard/pull/4) | Parsers estruturais | Corrige a divisão de parâmetros aninhados em JavaScript/TypeScript, Go e Rust. Os parsers seguem heurísticos e não substituem compiladores. |
| [#5](https://github.com/dudualves7845/vibeguard/pull/5) | Imports locais JS/TS | Resolve imports relativos pelo caminho do arquivo, incluindo extensões e diretórios `index`. Aliases como `@/` e `~/` são aceitos sem validar o destino; limites de workspace ainda são aproximados. |
| [#6](https://github.com/dudualves7845/vibeguard/pull/6) | Duplicação JS/TS | Compara funções nomeadas de topo com corpo. Ignora métodos, funções aninhadas e assinaturas de overload sem corpo. |
| [#7](https://github.com/dudualves7845/vibeguard/pull/7) | Complexidade | Mede complexidade ciclomática em cinco linguagens. Python usa AST; as outras quatro usam heurísticas sobre construções reconhecidas. |
| [#8](https://github.com/dudualves7845/vibeguard/pull/8) | Cache | Cache em memória por `SnapshotEngine`, limitado a 10 mil caminhos. Cada captura ainda relê e calcula hash do conteúdo; engines e processos não compartilham entradas. |
| [#9](https://github.com/dudualves7845/vibeguard/pull/9) | Invalidação do watcher | Recarrega dependências após mudanças nos manifests reconhecidos e relê regras após mudanças em `.vibeguard.json`. Uma mudança de manifest reavalia o projeto inteiro. |

## Próximas lacunas

1. **Compatibilidade de baseline:** snapshots persistidos usam schema v2 e ainda
   não guardam um fingerprint do analisador. Definir versão do analisador,
   política de migração e fluxo explícito para revisar deriva causada por uma
   atualização do parser.
2. **Escala:** registrar medições reproduzíveis de 10 mil, 50 mil e 100 mil
   arquivos com:

   ```bash
   python -m benchmarks.snapshot_benchmark --files 10000 50000 100000
   ```

   Ainda falta medir memória, avaliação e watcher, e avaliar como reduzir
   leituras sem depender de timestamps como prova de conteúdo inalterado.
3. **Imports em monorepos:** validar destinos de aliases configuráveis e limites
   entre workspaces. Estender resolução local com contexto de origem para Go,
   Rust e projetos com múltiplos manifests, mantendo falsos positivos
   controlados.
4. **Parsers e duplicações:** expandir casos estruturais por linguagem com
   corpus de fixtures e comparar resultados com ferramentas nativas. Documentar
   construções reconhecidas e não reconhecidas.
5. **Complexidade:** comparar as estimativas heurísticas com ferramentas nativas
   em amostras representativas e calibrar os casos de switch, match, macros,
   decorators e sintaxe incompleta.
6. **Distribuição:** automatizar build e instalação limpa de wheel e sdist,
   sincronizar metadados de versão e documentar o processo de publicação.
7. **Integrações CI:** validar o contrato de exit codes, JSON e SARIF em
   workflows reais de GitHub, GitLab e Jenkins, preservando permissões mínimas.

## Critérios de conclusão

Cada item deve incluir testes focados, suíte completa, verificação de contratos
públicos e baseline, resultados de CI nas plataformas suportadas, limites
documentados e evidência de desempenho quando a mudança afetar escala. Alterar
ou publicar `main` exige aprovação explícita do mantenedor.
