import io
from docx import Document
from docx.shared import Pt, Cm, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
import asyncio
from pathlib import Path

LOGO_PATH = Path(__file__).parent.parent / "assets" / "logo.png"

# ─── Цвета ───────────────────────────────────────────────
RED  = RGBColor(0xCC, 0x00, 0x00)
DARK = RGBColor(0x1A, 0x1A, 0x1A)
GRAY = RGBColor(0x55, 0x55, 0x55)

REPORT_TYPE_TITLES = {
    "quarterly":   "ҲИСОБОТ",
    "semi_annual": "МАЪЛУМОТНОМА",
    "annual":      "ҲИСОБОТИ СОЛОНА",
}


async def generate_docx(data: dict) -> bytes:
    """Генерирует .docx и возвращает байты для отправки в Telegram."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _build_docx, data)


def _build_docx(data: dict) -> bytes:
    doc = Document()

    # ─── Поля страницы (A4) ──────────────────────────────
    section = doc.sections[0]
    section.page_width  = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin   = Cm(3)
    section.right_margin  = Cm(2)
    section.top_margin    = Cm(2)
    section.bottom_margin = Cm(2)

    _set_default_font(doc)
    _build_header(doc, data)
    _build_title(doc, data)
    _build_body(doc, data)
    _build_signature(doc, data)

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.read()


# ─── Шрифт по умолчанию ──────────────────────────────────
def _set_default_font(doc: Document):
    style = doc.styles["Normal"]
    font  = style.font
    font.name = "Times New Roman"
    font.size = Pt(12)
    font.color.rgb = DARK
    # Для таджикского кириллица
    rPr = style.element.get_or_add_rPr()
    rFonts = OxmlElement("w:rFonts")
    rFonts.set(qn("w:cs"), "Times New Roman")
    rPr.insert(0, rFonts)


# ─── Шапка: лого | название | адресат ────────────────────
def _build_header(doc: Document, data: dict):
    table = doc.add_table(rows=1, cols=3)
    table.autofit = False

    # Ширины колонок в twips (1 cm = 567 twips)
    widths = [Cm(2.5), Cm(10), Cm(5.5)]
    for i, cell in enumerate(table.rows[0].cells):
        cell.width = widths[i]
        _remove_cell_borders(cell)

    # Колонка 1: логотип
    logo_cell = table.rows[0].cells[0]
    logo_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    logo_para = logo_cell.paragraphs[0]
    logo_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if LOGO_PATH.exists():
        run = logo_para.add_run()
        run.add_picture(str(LOGO_PATH), width=Cm(2.0))

    # Колонка 2: название организации
    name_cell = table.rows[0].cells[1]
    name_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    _remove_cell_borders(name_cell)

    p1 = name_cell.paragraphs[0]
    p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = p1.add_run("ҶАМЪИЯТИ ҲИЛОЛИ АҲМАРИ ТОҶИКИСТОН")
    r1.bold = True
    r1.font.size = Pt(11)
    r1.font.color.rgb = RED
    r1.font.name = "Times New Roman"

    p2 = _add_para(name_cell, "", WD_ALIGN_PARAGRAPH.CENTER)
    r2 = p2.add_run("Филиал дар ноҳияи Бобоҷон Ғафуров")
    r2.bold = True
    r2.font.size = Pt(10)
    r2.font.color.rgb = DARK
    r2.font.name = "Times New Roman"

    p3 = _add_para(name_cell, "", WD_ALIGN_PARAGRAPH.CENTER)
    r3 = p3.add_run("Вилояти Суғд, Ҷумҳурии Тоҷикистон")
    r3.font.size = Pt(9)
    r3.font.color.rgb = GRAY
    r3.font.name = "Times New Roman"

    # Колонка 3: адресат
    addr_cell = table.rows[0].cells[2]
    addr_cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
    _remove_cell_borders(addr_cell)

    addressee_title = data.get("addressee_title", "Ба котиби иҷроияи\nФилиали ҶҲАТ дар Вилояти Суғд")
    addressee_name  = data.get("addressee_name", "мӯҳтарам Раҳимов А.Х.")

    for line in addressee_title.split("\n"):
        p = _add_para(addr_cell, "", WD_ALIGN_PARAGRAPH.RIGHT) if line != addressee_title.split("\n")[0] else addr_cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r = p.add_run(line)
        r.font.size  = Pt(9)
        r.font.color.rgb = GRAY
        r.font.name  = "Times New Roman"
        r.italic     = True

    p_name = _add_para(addr_cell, "", WD_ALIGN_PARAGRAPH.RIGHT)
    r_name = p_name.add_run(addressee_name)
    r_name.bold = True
    r_name.italic = True
    r_name.font.size  = Pt(9)
    r_name.font.color.rgb = DARK
    r_name.font.name  = "Times New Roman"

    # Красная линия под шапкой
    _add_bottom_border_to_table(table)

    doc.add_paragraph()  # отступ


# ─── Заголовок документа ─────────────────────────────────
def _build_title(doc: Document, data: dict):
    report_type = data.get("report_type", "quarterly")
    title_text  = REPORT_TYPE_TITLES.get(report_type, "ҲИСОБОТ")
    subtitle    = data.get("period_label", "")

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(12)
    p_title.paragraph_format.space_after  = Pt(4)
    r = p_title.add_run(title_text)
    r.bold = True
    r.font.size = Pt(14)
    r.font.color.rgb = DARK
    r.font.name = "Times New Roman"

    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_sub.paragraph_format.space_after = Pt(16)
    r_sub = p_sub.add_run(subtitle)
    r_sub.bold = True
    r_sub.font.size = Pt(12)
    r_sub.font.color.rgb = RED
    r_sub.font.name = "Times New Roman"


# ─── Тело документа ──────────────────────────────────────
def _build_body(doc: Document, data: dict):
    # Вводный абзац
    intro = data.get("intro_paragraph", "")
    if intro:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.first_line_indent = Cm(1.25)
        p.paragraph_format.space_after = Pt(8)
        p.paragraph_format.line_spacing = Pt(14)
        r = p.add_run(intro)
        r.font.size = Pt(12)
        r.font.name = "Times New Roman"
        r.font.color.rgb = DARK

    # Пронумерованные разделы
    for section in data.get("sections", []):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after  = Pt(6)
        p.paragraph_format.line_spacing = Pt(14)

        # Номер красным
        r_num = p.add_run(f"{section['number']}. ")
        r_num.bold = True
        r_num.font.size = Pt(12)
        r_num.font.color.rgb = RED
        r_num.font.name = "Times New Roman"

        # Текст чёрным
        r_txt = p.add_run(section.get("text", ""))
        r_txt.font.size = Pt(12)
        r_txt.font.color.rgb = DARK
        r_txt.font.name = "Times New Roman"

    # Финансовая заметка
    financial_note = data.get("financial_note", "")
    if financial_note:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.first_line_indent = Cm(1.25)
        p.paragraph_format.space_before = Pt(8)
        p.paragraph_format.line_spacing  = Pt(14)
        r = p.add_run(financial_note)
        r.font.size = Pt(12)
        r.font.name = "Times New Roman"
        r.font.color.rgb = DARK


# ─── Подпись ─────────────────────────────────────────────
def _build_signature(doc: Document, data: dict):
    # Линия перед подписью
    doc.add_paragraph()
    _add_horizontal_rule(doc)

    table = doc.add_table(rows=1, cols=2)
    table.autofit = False
    for cell in table.rows[0].cells:
        cell.width = Cm(9)
        _remove_cell_borders(cell)

    left_cell  = table.rows[0].cells[0]
    right_cell = table.rows[0].cells[1]

    # Левая: должность
    p_left = left_cell.paragraphs[0]
    p_left.alignment = WD_ALIGN_PARAGRAPH.LEFT
    r1 = p_left.add_run("Котиби иҷроияи Филиали")
    r1.font.size = Pt(11)
    r1.font.name = "Times New Roman"
    r1.font.color.rgb = DARK

    p_left2 = _add_para(left_cell, "", WD_ALIGN_PARAGRAPH.LEFT)
    r2 = p_left2.add_run("ҶҲАТ дар н.Б.Ғафуров:")
    r2.font.size = Pt(11)
    r2.font.name = "Times New Roman"
    r2.font.color.rgb = DARK

    # Правая: имя + дата
    p_right = right_cell.paragraphs[0]
    p_right.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r_name = p_right.add_run(data.get("signatory_name", "Нуридинов Ш.Ш."))
    r_name.bold = True
    r_name.font.size = Pt(11)
    r_name.font.name = "Times New Roman"
    r_name.font.color.rgb = DARK

    p_date = _add_para(right_cell, "", WD_ALIGN_PARAGRAPH.RIGHT)
    r_date = p_date.add_run(f"«{data.get('signatory_date', '')}»")
    r_date.italic = True
    r_date.font.size  = Pt(10)
    r_date.font.name  = "Times New Roman"
    r_date.font.color.rgb = GRAY


# ─── Вспомогательные функции ─────────────────────────────
def _add_para(cell, text: str, alignment) :
    p = cell.add_paragraph(text)
    p.alignment = alignment
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after  = Pt(2)
    return p


def _remove_cell_borders(cell):
    tc   = cell._tc
    tcPr = tc.get_or_add_tcPr()
    tcBorders = OxmlElement("w:tcBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        border = OxmlElement(f"w:{side}")
        border.set(qn("w:val"),  "none")
        border.set(qn("w:sz"),   "0")
        border.set(qn("w:space"), "0")
        border.set(qn("w:color"), "FFFFFF")
        tcBorders.append(border)
    tcPr.append(tcBorders)


def _add_bottom_border_to_table(table):
    """Красная линия под шапкой."""
    tbl    = table._tbl
    tblPr  = tbl.find(qn("w:tblPr"))
    if tblPr is None:
        tblPr = OxmlElement("w:tblPr")
        tbl.insert(0, tblPr)
    tblBorders = OxmlElement("w:tblBorders")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"),   "single")
    bottom.set(qn("w:sz"),    "8")
    bottom.set(qn("w:space"), "0")
    bottom.set(qn("w:color"), "CC0000")
    tblBorders.append(bottom)
    tblPr.append(tblBorders)


def _add_horizontal_rule(doc: Document):
    p    = doc.add_paragraph()
    pPr  = p._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    top  = OxmlElement("w:top")
    top.set(qn("w:val"),   "single")
    top.set(qn("w:sz"),    "4")
    top.set(qn("w:space"), "1")
    top.set(qn("w:color"), "CCCCCC")
    pBdr.append(top)
    pPr.append(pBdr)
    p.paragraph_format.space_before = Pt(16)
    p.paragraph_format.space_after  = Pt(4)
