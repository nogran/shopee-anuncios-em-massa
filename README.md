# Shopee anúncios em massa

MCP independente e sem estado para preparar anúncios da Shopee. Implementação
atual: **validação, prévia JSON e preenchimento do modelo básico oficial**,
com um produto e dois níveis de variação (Cor × Tamanho).
Não publica anúncios nem acessa uma loja.

## Instalação

Python 3.11 ou superior:

```sh
python -m venv .venv
python -m pip install -e '.[test]'
shopee-anuncios-mcp
```

Ative a `.venv` antes do `pip` e da execução, ou use o Python dela explicitamente.
O servidor usa stdio. Configure o cliente MCP para executar
`shopee-anuncios-mcp`, ou `python -m shopee_mcp.server` com o ambiente instalado.
Não são necessárias credenciais nesta etapa.

## Ferramentas disponíveis

- `validate_rows(rows)`: valida produtos, grade completa, identificadores únicos,
  GTIN com dígito verificador, preço positivo, estoque inteiro não negativo,
  fotos por cor, peso e dimensões positivos.
- `build_listings(rows)`: faz a mesma validação e retorna prévia JSON com índices
  dos níveis de variação. Sem `template_path`, continua sendo uma prévia sem escrita.
- `inspect_template(template_path)`: identifica o modelo básico verificado,
  mostra campos, requisitos, instruções e listas de opções, sem expor os
  identificadores privados da linha de controle.
- `validate_rows(rows, template_path)`: neste modo, `rows` são linhas por variante
  com letras de colunas como chaves, como `B`, `E`, `K`, `P`.
- `fill_workbook(template_path, output_path, rows, overwrite=false)`: valida essas
  linhas e preenche uma cópia local do Excel.
- `build_listings(rows, template_path, output_path?)`: transforma produtos
  `draft-v1` nas colunas reais. Sem saída, retorna as linhas para revisão; com
  saída, grava o Excel. Informa que `attributes` não tem destino no modelo básico.

## Modelo básico e arquivos locais

Configure `SHOPEEAM_WORKDIR` com uma pasta existente. Copie o modelo vazio para
essa pasta e use caminhos relativos. Caminhos externos, travessia por `..`,
links para fora da pasta e sobrescrita do modelo original são recusados.
Saídas existentes exigem `overwrite: true`. O servidor não consulta a rede.

O layout verificado é o arquivo básico fornecido em 2026-11-29, com nome de
download `Shopee_mass_upload_2026-11-30_basic_template.xlsx`: aba `Modelo`,
dados a partir da linha 7, 50 colunas de entrada (A–AX), AY reservada para erro.
Limite conservador desta implementação: 1.000 linhas, até a última linha comum
das listas de validação do arquivo. Alterações nos cabeçalhos ou instruções
fazem o MCP recusar o modelo, em vez de supor compatibilidade.

Exemplo de chamada após `inspect_template`:

```json
{
  "template_path": "modelo.xlsx",
  "output_path": "anuncios.xlsx",
  "rows": [{
    "B": "Produto de exemplo", "C": "Descrição fictícia para teste local.",
    "K": 49.9, "L": 10, "AA": 0.2
  }]
}
```

Para produtos com variantes, use `build_listings` com o mesmo formato do exemplo
`draft-v1`, mas com URLs HTTP(S) de imagens. Referências locais como `capa.jpg`
só servem na prévia sem template. Peso usa kg; dimensões do contrato de entrada
usam cm. O MCP não mede o pacote nem escolhe valores fiscais ou canal de envio.

A escrita modifica somente a aba `Modelo` (linhas novas e dimensão da área usada).
Todas as outras partes do ZIP ficam byte a byte iguais: abas auxiliares, listas
ocultas, estilos e metadados da loja. GTIN e SKUs são texto, preços e quantidades
são números; texto iniciado por `=` nunca vira fórmula.

Veja [o contrato provisório](CONTRATO-MCP.md) e
[o exemplo](examples/build-camiseta.json). O exemplo contém dados fictícios;
GTINs com checksum válido não significam códigos atribuídos pela GS1.

O pacote não fixa marca, conta, cores, tamanhos, preço ou estoque de uma loja.
As variantes devem cobrir exatamente as opções declaradas pelo chamador.
EANs são recebidos como texto e preservados; nunca são gerados pelo MCP.

## Limites desta versão

`ok: true` confirma somente as validações locais. `ready_for_upload: false`
permanece também no Excel: o arquivo ainda exige revisão e não foi submetido
à Shopee. Atributos da categoria são preenchidos em etapa posterior na Central
do Vendedor; o modelo básico não tem colunas para eles. Taxas, aplicabilidade
fiscal, elegibilidade logística e prazo de encomenda por categoria não são
decididos pelo MCP. Os limites de título, descrição, preço, estoque e variações
implementados vêm das instruções do arquivo fornecido, sem alegação de que
representam todas as regras atuais da plataforma.
URLs de imagens são verificadas apenas sintaticamente, sem leitura ou auditoria.
Duplicados são identificados pelo `product_id`, SKU e GTIN dentro do lote;
não há comparação com os anúncios já existentes na loja. O chamador deve usar
o mesmo `product_id` para versões da mesma estampa.

Próximas etapas: piloto revisado na Central do Vendedor; tratamento de atributos
por categoria; contrato comum consolidado com o MCP do Mercado Livre;
consulta da loja e estatísticas quando houver acesso autorizado. Upload de
fotos requer integração própria. OAuth/publicação ficam para a etapa posterior
ao piloto. Ferramentas ainda não implementadas não são anunciadas pelo servidor.

## Testes

```sh
python -m pytest -q
```

Para testar também o arquivo real, defina `SHOPEE_TEST_TEMPLATE` com seu caminho
absoluto. Os testes comuns usam uma fixture sintética, sem metadados de vendedor.
O arquivo original é somente lido e não deve ser versionado. A renderização via
Artifact Tool exige normalizar `activePane="bottom_left"` em uma cópia de inspeção;
esse valor está no original e é preservado pelo gerador. O renderizador também
mostra o preenchimento sem cor do original como preto; o fundo foi ajustado
somente na visualização de teste, sem exportação dessa cópia. Não há fórmulas para
recalcular na aba de entrada verificada.

Licença MIT. A estrutura e o vocabulário seguem o MCP
[mercado-livre-anuncios-em-massa](https://github.com/nogran/mercado-livre-anuncios-em-massa).
A biblioteca comum será extraída somente após comparar implementações reais.
