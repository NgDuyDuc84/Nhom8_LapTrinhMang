from pathlib import Path
from zipfile import ZipFile
from copy import deepcopy
from lxml import etree

SOURCE = Path('D:/BaoCaoNetGuard.docx')
OUTPUT = Path('D:/Nhom8_LapTrinhMang/BaoCaoNetGuard_da_sua.docx')
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
NS = {'w': W}
def q(name): return '{%s}%s' % (W, name)
def set_child(parent, name, **attrs):
    el = parent.find(q(name))
    if el is None:
        el = etree.SubElement(parent, q(name))
    el.attrib.clear()
    for key, value in attrs.items(): el.set(q(key), str(value))
    return el
def props(parent, name):
    el = parent.find(q(name))
    if el is None:
        el = etree.Element(q(name)); parent.insert(0, el)
    return el
def borders(parent, name):
    el = set_child(parent, name)
    for child in list(el): el.remove(child)
    for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        set_child(el, side, val='single', sz=4, color='000000', space=0)
def format_table(table, widths, heights):
    tp = props(table, 'tblPr')
    set_child(tp, 'tblW', w=sum(widths), type='dxa')
    set_child(tp, 'tblInd', w=0, type='dxa')
    set_child(tp, 'jc', val='center')
    set_child(tp, 'tblLayout', type='fixed')
    borders(tp, 'tblBorders')
    margin = set_child(tp, 'tblCellMar')
    for side, value in [('top',80),('left',90),('bottom',80),('right',90)]:
        set_child(margin, side, w=value, type='dxa')
    grid = table.find(q('tblGrid'))
    for child in list(grid): grid.remove(child)
    for width in widths:
        etree.SubElement(grid, q('gridCol')).set(q('w'),str(width))
    for ri, row in enumerate(table.findall(q('tr'))):
        rp = props(row, 'trPr')
        set_child(rp, 'trHeight', val=heights[ri], hRule='atLeast')
        set_child(rp, 'cantSplit')
        for ci, cell in enumerate(row.findall(q('tc'))):
            cp = props(cell, 'tcPr')
            set_child(cp, 'tcW', w=widths[ci], type='dxa')
            set_child(cp, 'vAlign', val='center' if len(widths)==5 else 'top')
            old = cp.find(q('tcBorders'))
            if old is not None: cp.remove(old)
            for p in cell.findall(q('p')):
                pp = props(p, 'pPr')
                set_child(pp,'jc',val='center')
                set_child(pp,'spacing',before=0,after=0,line=240,lineRule='auto')
                set_child(pp,'ind',left=0,right=0,firstLine=0)
                set_child(pp,'keepNext',val='false')
                for run in p.findall(q('r')):
                    rpr=props(run,'rPr')
                    set_child(rpr,'rFonts',ascii='Times New Roman',hAnsi='Times New Roman',cs='Times New Roman')
                    set_child(rpr,'sz',val=28)
                    set_child(rpr,'szCs',val=28)

with ZipFile(SOURCE) as zin:
    root=etree.fromstring(zin.read('word/document.xml'))
    body=root.find(q('body'))
    tables=body.findall(q('tbl'))
    members, signatures=tables[1:3]
    before_text=root.xpath('//w:t/text()',namespaces=NS)
    # Keep the template's four signature positions, with matching column widths.
    for cell in signatures.findall('.//'+q('tc')):
        for p in list(cell.findall(q('p'))):
            if not p.xpath('.//w:t',namespaces=NS): cell.remove(p)
    format_table(members,[600,2700,1850,1850,2071],[567]*4)
    format_table(signatures,[4535,4536],[3402,3402])
    # Use a single controlled blank line between the two frames.
    spacer=members.getnext()
    set_child(props(spacer,'pPr'),'spacing',before=0,after=0,line=240,lineRule='auto')
    assert root.xpath('//w:t/text()',namespaces=NS)==before_text
    # Confirm that the targeted frames are the only changed body elements.
    original=etree.fromstring(zin.read('word/document.xml')).find(q('body'))
    changed=[i for i,(a,b) in enumerate(zip(original,body)) if etree.tostring(a)!=etree.tostring(b)]
    assert changed==[3,4,5],changed
    with ZipFile(OUTPUT,'w') as zout:
        for item in zin.infolist():
            data=etree.tostring(root,xml_declaration=True,encoding='UTF-8',standalone=True) if item.filename=='word/document.xml' else zin.read(item.filename)
            zout.writestr(item,data)
print(OUTPUT)
print('Changed body elements:',changed)
