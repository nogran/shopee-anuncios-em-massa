# Contrato provisório — draft-v1

Este documento descreve somente a primeira fatia do MCP Shopee. Não substitui
o contrato comum multi-marketplace, ainda pendente. Os nomes das ferramentas
seguem o MCP ML; o formato das linhas é específico desta prévia, sem letras
de colunas presumidas.

`validate_rows` e `build_listings` recebem `{ "rows": [produto, ...] }`.
Cada produto contém:

| Campo | Conteúdo |
|---|---|
| product_id | identificador estável da estampa/produto; um por lote |
| title, description | textos não vazios |
| category_id | categoria fornecida pelo chamador; ainda sem consulta remota |
| attributes | mapa de atributos para valores textuais |
| images | referências de imagens em ordem, sem upload |
| package | weight_kg, length_cm, width_cm, height_cm; positivos e finitos |
| colors | lista de `{name, image}`, com nomes únicos |
| sizes | lista de tamanhos textuais únicos |
| variants | lista de `{sku, color, size, gtin, price, stock}` |

Campos desconhecidos são recusados. GTIN é texto ASCII com 8, 12, 13 ou 14
dígitos e checksum válido. Preço é número positivo e finito; estoque é inteiro
não negativo. Todos os pares Cor × Tamanho devem aparecer exatamente uma vez.
IDs, SKUs e opções são comparados sem diferenciar maiúsculas de minúsculas.
GTINs equivalentes com zeros à esquerda são comparados na forma de 14 dígitos,
sem modificar o valor original retornado.

Validação: `{ok, errors: [{row, column, message}]}`, com linha iniciando em 1;
`row: null` indica erro do lote. `column` usa caminho como `variants.0.stock`.
Entradas rejeitadas nunca são repetidas nas mensagens de erro.

Montagem inválida retorna a mesma validação, sem resultado parcial. Montagem
válida retorna `marketplace: shopee`, `schema_version: draft-v1`, `mode: preview`,
`ready_for_upload: false`, `limitations`, contagens e `listings`.
Cada anúncio tem `variation_levels` e variantes com `tier_index` de base zero,
na ordem Cor, Tamanho. Não há parâmetros `apply`, token ou conta.

## Extensão para o modelo básico

As chamadas sem `template_path` mantêm `draft-v1`. Todas as linhas continuam
inline. Arquivos ficam restritos a `SHOPEEAM_WORKDIR`.

| Ferramenta | Entrada e resultado |
|---|---|
| inspect_template | `template_path`; retorna hash, campos, instruções, opções e capacidade |
| validate_rows com template_path | `rows` com letras de colunas, uma linha por variante; valida os limites locais do modelo |
| fill_workbook | `template_path`, `output_path`, `rows`, `overwrite=false`; valida e escreve cópia do modelo |
| build_listings com template_path | produtos draft-v1; mapeia para linhas do Excel, valida e retorna as linhas; `output_path` opcional grava a cópia |

Mapeamento: categoria A; título B; descrição C; produto D/E; Cor F/G/H;
Tamanho I/J; preço K; estoque L; SKU M; GTIN P; capa/galeria R–Z;
peso AA; comprimento/largura/altura AB–AD. O restante pode ser fornecido
explicitamente por `fill_workbook`, após inspeção do modelo. AY é somente leitura.
Não há linha pai extra: todas as variantes repetem E para formar um produto.

`attributes` não é mapeado: a montagem retorna `unmapped_fields: ["attributes"]`
e aviso de complemento na Central do Vendedor. Identificadores, incluindo GTIN,
devem ser strings; colunas numéricas exigem números JSON, sem vírgula decimal.
Cabeçalhos e instruções devem coincidir com o layout verificado.

Validação inválida retorna `ok: false` e não escreve arquivo. Erros de arquivo
e modelo retornam `is_error: true` no MCP, com `{code, detail}` estruturado.
A escrita retorna caminho relativo, hash de saída, hash do modelo e quantidade
de linhas. `ready_for_upload: false` indica que não houve validação pela loja.
O arquivo original não pode ser sobrescrito, mesmo com `overwrite: true`.
