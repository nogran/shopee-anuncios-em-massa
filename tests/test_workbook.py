"""Synthetic, seller-free fixtures; optional verification against a local official file."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import pytest
from mcp import Client

from shopee_mcp.server import server
from shopee_mcp.workbook import BasicWorkbook, CONTRACT, NS, WorkbookError, workbook_rows
from shopee_mcp.workdir import WorkDir
from test_listings import row


def fixture_bytes():
    chunks, strings = [], ["basic", "synthetic-seller"]
    for number, key in ((1, "descriptor"), (3, "name"), (4, "requirement"), (5, "help"), (6, "constraint")):
        cells = []
        for field in CONTRACT["fields"]:
            strings.append(field[key])
            cells.append(f'<c r="{field["column"]}{number}" t="s"><v>{len(strings)-1}</v></c>')
        chunks.append(f'<row r="{number}">' + ''.join(cells) + '</row>')
        if number == 1:
            chunks.append('<row r="2"><c r="A2" t="s"><v>0</v></c><c r="D2" t="s"><v>1</v></c></row>')
    sheet = (f'<worksheet xmlns="{NS["s"]}"><dimension ref="A1"/>'
             '<cols><col min="1" max="51" style="6"/></cols><sheetData>' + ''.join(chunks) +
             '</sheetData><dataValidations count="1"><dataValidation type="list" sqref="AE7:AE1007">'
             '<formula1>"Ligado,Desativado"</formula1></dataValidation></dataValidations></worksheet>')
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        archive.writestr('xl/sharedStrings.xml', f'<sst xmlns="{NS["s"]}">' +
                         ''.join(f'<si><t>{escape(s)}</t></si>' for s in strings) + '</sst>')
        archive.writestr('xl/workbook.xml', f'<workbook xmlns="{NS["s"]}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Modelo" sheetId="1" r:id="data"/></sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="data" Target="worksheets/sheet2.xml"/></Relationships>')
        archive.writestr('xl/worksheets/sheet2.xml', sheet)
        archive.writestr('untouched.bin', b'preserve every byte')
    return output.getvalue()


@pytest.fixture
def template():
    return BasicWorkbook(fixture_bytes())


@pytest.fixture
def products(row):
    row['category_id'] = '123456'  # Synthetic category; not a category recommendation.
    row['images'] = ['https://example.com/cover.jpg', 'https://example.com/chart.jpg']
    for index, color in enumerate(row['colors']):
        color['image'] = f'https://example.com/color-{index}.jpg'
    return [row]


@pytest.fixture
def rows(products):
    return workbook_rows(products)[0]


def cells(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        root = ET.fromstring(archive.read('xl/worksheets/sheet2.xml'))
        return {c.get('r'): c for c in root.findall('s:sheetData/s:row/s:c', NS)}


def test_inspection_does_not_expose_seller_metadata(template):
    summary = template.inspect()
    assert summary['first_row'] == 7 and summary['rows_per_batch'] == 1000
    assert len(summary['fields']) == 50
    assert 'synthetic-seller' not in json.dumps(summary)
    assert summary['options']['AE'] == ['Ligado', 'Desativado']


def test_map_and_fill_preserve_parts_and_text_identifiers(template, products, rows):
    original = deepcopy(products)
    assert len(rows) == 14
    assert {r['E'] for r in rows} == {products[0]['product_id']}
    raw, result = template.fill(rows)
    assert result['ok'] and products == original
    with zipfile.ZipFile(io.BytesIO(template.raw)) as source, zipfile.ZipFile(io.BytesIO(raw)) as output:
        assert source.namelist() == output.namelist()
        for name in source.namelist():
            if name != template.part:
                assert source.read(name) == output.read(name)
        assert source.read(template.part).split(b'</sheetData>')[1] == output.read(template.part).split(b'</sheetData>')[1]
    written = cells(raw)
    assert written['P7'].get('t') == 'inlineStr'
    assert ''.join(written['P7'].itertext()) == products[0]['variants'][0]['gtin']
    assert written['K7'].get('t') is None
    assert float(written['K7'].findtext('s:v', namespaces=NS)) == 49.9
    assert 'M20' in written and 'M21' not in written
    assert written['P7'].get('s') == '6'
    with pytest.raises(WorkbookError, match='empty template'):
        BasicWorkbook(raw).fill(rows)


@pytest.mark.parametrize('change', [
    lambda r: r[0].update(AY='not writable'),
    lambda r: r[0].update(ZZ='unknown'),
    lambda r: r[0].update(B='x'),
    lambda r: r[0].update(C='short'),
    lambda r: r[0].update(K='49.90'),
    lambda r: r[0].update(K=float('inf')),
    lambda r: r[0].update(K=0.99),
    lambda r: r[0].update(K=100001),
    lambda r: r[0].update(L=True),
    lambda r: r[0].update(L=1.5),
    lambda r: r[0].update(P=123456789),
    lambda r: r[0].update(P='0000000000018'),
    lambda r: r[0].update(H='local.jpg'),
    lambda r: r[0].update(H='https://user:secret@example.com/a.jpg'),
    lambda r: r[0].update(AE='Ativar'),  # Example tab is not the actual template contract.
    lambda r: r[0].update(AA=0),
    lambda r: r[0].pop('AD'),
    lambda r: r[0].update(AG='123'),
    lambda r: r[0].update(A='category-to-confirm'),
    lambda r: r[0].update(N=123, O='https://example.com/chart.jpg'),
    lambda r: r[0].update(J=''),
    lambda r: r[0].update(B='invalid\x00text'),
    lambda r: r[1].update(M=r[0]['M']),
    lambda r: r[1].update(P='0'+r[0]['P']),
    lambda r: r[1].update(G=r[0]['G'], J=r[0]['J']),
    lambda r: r[1].update(H='https://example.com/different.jpg'),
    lambda r: r[1].update(B='Different title'),
    lambda r: r[1].update(K=r[0]['K'] * 4.01),
])
def test_invalid_rows_never_produce_a_workbook(template, rows, change):
    change(rows)
    raw, result = template.fill(rows)
    assert raw is None and not result['ok'] and result['errors']


def test_text_is_not_a_formula(template, rows):
    rows[0]['M'] = '=HYPERLINK("https://example.com")'
    raw, result = template.fill(rows)
    assert result['ok']
    cell = cells(raw)['M7']
    assert cell.find('s:f', NS) is None
    assert cell.get('t') == 'inlineStr'


def test_variant_count_limit(template, rows):
    sample = rows[0]
    many = [{**sample, 'G': f'Color {i}', 'J': '4', 'M': f'SKU-{i}', 'P': ''} for i in range(51)]
    assert not template.validate(many)['ok']
    for item in many:
        item['I'] = item['J'] = ''
    assert not template.validate(many[:21])['ok']
    assert template.validate(many[:20])['ok']


def test_empty_too_many_and_invalid_archive(template, rows):
    assert not template.validate([])['ok']
    assert not template.validate(rows * 72)['ok']
    with pytest.raises(WorkbookError):
        BasicWorkbook(b'not a zip')
    changed = template.raw
    with zipfile.ZipFile(io.BytesIO(changed)) as source:
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as target:
            for name in source.namelist():
                data = source.read(name)
                if name == 'xl/sharedStrings.xml':
                    data = data.replace(b'ps_gtin_code', b'unknown_gtin')
                target.writestr(name, data)
    with pytest.raises(WorkbookError) as error:
        BasicWorkbook(output.getvalue())
    assert error.value.code == 'UNSUPPORTED_TEMPLATE'


def test_workdir_atomic_write_and_overwrite_policy(tmp_path, monkeypatch, template, rows):
    monkeypatch.setenv('SHOPEEAM_WORKDIR', str(tmp_path))
    (tmp_path / 'template.xlsx').write_bytes(template.raw)
    work = WorkDir()
    raw, _ = template.fill(rows)
    assert work.write('template.xlsx', 'output.xlsx', raw) == 'output.xlsx'
    with pytest.raises(WorkbookError) as error:
        work.write('template.xlsx', 'output.xlsx', raw)
    assert error.value.code == 'OUTPUT_EXISTS'
    work.write('template.xlsx', 'output.xlsx', raw, overwrite=True)
    with pytest.raises(WorkbookError) as error:
        work.write('template.xlsx', 'template.xlsx', raw, overwrite=True)
    assert error.value.code == 'TEMPLATE_OVERWRITE'
    for path in ('../outside.xlsx', str(tmp_path.parent / 'outside.xlsx'), 'a.xlsx:secret', 'out.json'):
        with pytest.raises(WorkbookError):
            work.resolve(path)
    assert not list(tmp_path.glob('.shopee-*'))
    assert (tmp_path / 'template.xlsx').read_bytes() == template.raw


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@pytest.mark.anyio
async def test_mcp_workbook_roundtrip(tmp_path, monkeypatch, template, products, rows):
    monkeypatch.setenv('SHOPEEAM_WORKDIR', str(tmp_path))
    (tmp_path / 'template.xlsx').write_bytes(template.raw)
    async with Client(server) as client:
        inspected = await client.call_tool('inspect_template', {'template_path': 'template.xlsx'})
        assert inspected.structured_content['first_row'] == 7
        preview = await client.call_tool('build_listings', {'rows': products, 'template_path': 'template.xlsx'})
        assert preview.structured_content['rows'] == rows
        assert preview.structured_content['unmapped_fields'] == ['attributes']
        built = await client.call_tool('build_listings', {'rows': products, 'template_path': 'template.xlsx', 'output_path': 'built.xlsx'})
        assert not built.is_error and built.structured_content['row_count'] == 14
        filled = await client.call_tool('fill_workbook', {'rows': rows, 'template_path': 'template.xlsx', 'output_path': 'filled.xlsx'})
        assert filled.structured_content['ok']
        validated = await client.call_tool('validate_rows', {'rows': rows, 'template_path': 'template.xlsx'})
        assert validated.structured_content['ok']
        bad = await client.call_tool('inspect_template', {'template_path': '../outside.xlsx'})
        assert bad.is_error and bad.structured_content['code'] == 'PATH_OUTSIDE_WORKDIR'
        missing = await client.call_tool('inspect_template', {'template_path': 'missing.xlsx'})
        assert missing.is_error and missing.structured_content['code'] == 'FILE_ERROR'
        rejected = await client.call_tool('fill_workbook', {'rows': [], 'template_path': 'template.xlsx', 'output_path': 'invalid.xlsx'})
        assert not rejected.structured_content['ok']
        assert not (tmp_path / 'invalid.xlsx').exists()


def test_supplied_template_if_available(rows):
    path = os.environ.get('SHOPEE_TEST_TEMPLATE')
    if not path:
        pytest.skip('Set SHOPEE_TEST_TEMPLATE to verify a local official template; never commit seller metadata.')
    original = Path(path).read_bytes()
    template = BasicWorkbook(original)
    raw, result = template.fill(rows)
    assert result['ok']
    with zipfile.ZipFile(io.BytesIO(original)) as source, zipfile.ZipFile(io.BytesIO(raw)) as output:
        assert [name for name in source.namelist() if source.read(name) != output.read(name)] == [template.part]
    assert cells(raw)['P7'].get('t') == 'inlineStr'
    assert Path(path).read_bytes() == original
