"""
Excel (.xlsx) reader and writer using ONLY Python standard library (zipfile + xml.etree.ElementTree).
Supports:
- Reading .xlsx workbooks into sheets -> list of rows (handling shared strings, inline strings, numbers, dates)
- Writing .xlsx workbooks with multiple sheets, styled headers, numeric cells, and column widths.
"""

import io
import zipfile
import datetime
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape


NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def _col_letter_to_index(col_str: str) -> int:
    """Convert 'A' -> 0, 'B' -> 1, 'AA' -> 26."""
    idx = 0
    for ch in col_str:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord('A') + 1)
    return idx - 1


def _col_index_to_letter(idx: int) -> str:
    """Convert 0 -> 'A', 1 -> 'B', 26 -> 'AA'."""
    letters = []
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _split_cell_ref(ref: str) -> int:
    """Extract column index from cell reference like 'C12'."""
    col_part = "".join(ch for ch in ref if ch.isalpha())
    return _col_letter_to_index(col_part) if col_part else 0


def _excel_serial_to_date(serial: float) -> str:
    """Convert Excel 1900 date serial number to YYYY-MM-DD."""
    try:
        days = int(float(serial))
        if days > 59:
            days -= 1  # Excel 1900 leap year bug
        base = datetime.date(1899, 12, 31)
        dt = base + datetime.timedelta(days=days)
        return dt.isoformat()
    except Exception:
        return str(serial)


def read_xlsx_bytes(file_bytes: bytes) -> list[list[str]]:
    """
    Parse the first worksheet of an .xlsx file from raw bytes and return a list of rows (as strings).
    """
    with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
        names = zf.namelist()
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_xml = zf.read("xl/sharedStrings.xml")
            ss_root = ET.fromstring(ss_xml)
            for si in ss_root.findall(f"{{{NS_MAIN}}}si"):
                texts = [t.text or "" for t in si.iter(f"{{{NS_MAIN}}}t")]
                shared_strings.append("".join(texts))

        # Detect date styles from styles.xml if present
        date_style_indices: set[int] = set()
        if "xl/styles.xml" in names:
            try:
                st_root = ET.fromstring(zf.read("xl/styles.xml"))
                custom_date_numfmts: set[int] = set()
                numfmts_el = st_root.find(f"{{{NS_MAIN}}}numFmts")
                if numfmts_el is not None:
                    for nf in numfmts_el.findall(f"{{{NS_MAIN}}}numFmt"):
                        nf_id = int(nf.attrib.get("numFmtId", "0"))
                        code = nf.attrib.get("formatCode", "").lower()
                        if any(tok in code for tok in ("yy", "mm", "dd", "d/", "/m", "m/")):
                            custom_date_numfmts.add(nf_id)
                builtin_date_ids = {14, 15, 16, 17, 18, 19, 20, 21, 22, 45, 46, 47}
                cellxfs = st_root.find(f"{{{NS_MAIN}}}cellXfs")
                if cellxfs is not None:
                    for idx, xf in enumerate(cellxfs.findall(f"{{{NS_MAIN}}}xf")):
                        nf_id = int(xf.attrib.get("numFmtId", "0"))
                        if nf_id in builtin_date_ids or nf_id in custom_date_numfmts:
                            date_style_indices.add(idx)
            except Exception:
                pass

        # Find first worksheet
        sheet_files = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheet_files:
            raise ValueError("No worksheet found in .xlsx file")

        sheet_root = ET.fromstring(zf.read(sheet_files[0]))
        rows_out: list[list[str]] = []
        max_cols = 0

        for row_el in sheet_root.iter(f"{{{NS_MAIN}}}row"):
            row_dict: dict[int, str] = {}
            for idx, cell in enumerate(row_el.findall(f"{{{NS_MAIN}}}c")):
                ref = cell.attrib.get("r", "")
                col_idx = _split_cell_ref(ref) if ref else idx
                c_type = cell.attrib.get("t", "")
                s_idx = int(cell.attrib.get("s", "-1"))
                v_el = cell.find(f"{{{NS_MAIN}}}v")
                is_el = cell.find(f"{{{NS_MAIN}}}is")

                val_str = ""
                if c_type == "s" and v_el is not None and v_el.text is not None:
                    s_pos = int(v_el.text)
                    if 0 <= s_pos < len(shared_strings):
                        val_str = shared_strings[s_pos]
                elif c_type == "inlineStr" and is_el is not None:
                    texts = [t.text or "" for t in is_el.iter(f"{{{NS_MAIN}}}t")]
                    val_str = "".join(texts)
                elif v_el is not None and v_el.text is not None:
                    raw_val = v_el.text.strip()
                    if c_type in ("str", "b", "e"):
                        val_str = raw_val
                    elif s_idx in date_style_indices:
                        try:
                            fval = float(raw_val)
                            if 20000 <= fval <= 65000:
                                val_str = _excel_serial_to_date(fval)
                            else:
                                val_str = raw_val
                        except ValueError:
                            val_str = raw_val
                    else:
                        val_str = raw_val
                row_dict[col_idx] = val_str.strip()
            if row_dict:
                row_max = max(row_dict.keys()) + 1
                if row_max > max_cols:
                    max_cols = row_max
                row_list = [row_dict.get(i, "") for i in range(row_max)]
                if any(cell != "" for cell in row_list):
                    rows_out.append(row_list)

        # Normalize row lengths
        for r in rows_out:
            if len(r) < max_cols:
                r.extend([""] * (max_cols - len(r)))
        return rows_out


def write_xlsx_bytes(sheets: list[dict]) -> bytes:
    """
    Create an .xlsx file in memory from a list of sheet dicts:
    [
        {
            "name": "Income Statement",
            "rows": [
                ["Account", "Amount"],
                ["4000 - Sales Revenue", 12500.00],
            ]
        }
    ]
    Returns raw .xlsx bytes.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # [Content_Types].xml
        sheet_overrides = "\n".join(
            f'  <Override PartName="/xl/worksheets/sheet{i+1}.xml" '
            f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(len(sheets))
        )
        content_types = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
{sheet_overrides}
</Types>"""
        zf.writestr("[Content_Types].xml", content_types)

        # _rels/.rels
        rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
        zf.writestr("_rels/.rels", rels)

        # xl/_rels/workbook.xml.rels
        wb_rels_items = "\n".join(
            f'  <Relationship Id="rId{i+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i+1}.xml"/>'
            for i in range(len(sheets))
        )
        style_rid = f"rId{len(sheets)+1}"
        wb_rels = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
{wb_rels_items}
  <Relationship Id="{style_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)

        # xl/workbook.xml
        sheet_tags = "\n".join(
            f'    <sheet name="{escape(s.get("name", f"Sheet{i+1}")[:31])}" sheetId="{i+1}" r:id="rId{i+1}"/>'
            for i, s in enumerate(sheets)
        )
        workbook_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
{sheet_tags}
  </sheets>
</workbook>"""
        zf.writestr("xl/workbook.xml", workbook_xml)

        # xl/styles.xml (0=Normal, 1=Bold Header, 2=Currency/Number #,##0.00, 3=Bold Currency)
        styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="1">
    <numFmt numFmtId="164" formatCode="#,##0.00;(#,##0.00);&quot;-&quot;"/>
  </numFmts>
  <fonts count="2">
    <font><sz val="11"/><name val="Calibri"/></font>
    <font><b/><sz val="11"/><name val="Calibri"/></font>
  </fonts>
  <fills count="3">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFF1F5F9"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left/><right/>
      <top style="thin"><color rgb="FFCBD5E1"/></top>
      <bottom style="double"><color rgb="FF0F172A"/></bottom>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="4">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
    <xf numFmtId="164" fontId="1" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1"/>
  </cellXfs>
</styleSheet>"""
        zf.writestr("xl/styles.xml", styles_xml)

        # Worksheets
        for s_idx, sheet in enumerate(sheets):
            rows = sheet.get("rows", [])
            row_xml_parts = []
            for r_idx, row in enumerate(rows, start=1):
                cells_xml = []
                is_header = (r_idx <= 4)
                is_total_row = False
                if row and isinstance(row[0], str) and row[0].strip().upper().startswith("TOTAL"):
                    is_total_row = True

                for c_idx, val in enumerate(row):
                    col_ref = f"{_col_index_to_letter(c_idx)}{r_idx}"
                    if val is None or val == "":
                        continue
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        style_id = "3" if is_total_row else "2"
                        cells_xml.append(f'<c r="{col_ref}" s="{style_id}"><v>{val}</v></c>')
                    else:
                        style_id = "1" if (is_header or is_total_row) else "0"
                        text_escaped = escape(str(val))
                        cells_xml.append(
                            f'<c r="{col_ref}" t="inlineStr" s="{style_id}"><is><t>{text_escaped}</t></is></c>'
                        )
                row_xml_parts.append(f'    <row r="{r_idx}">{"".join(cells_xml)}</row>')

            sheet_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <cols>
    <col min="1" max="1" width="38" customWidth="1"/>
    <col min="2" max="10" width="18" customWidth="1"/>
  </cols>
  <sheetData>
{chr(10).join(row_xml_parts)}
  </sheetData>
</worksheet>"""
            zf.writestr(f"xl/worksheets/sheet{s_idx+1}.xml", sheet_xml)

    return buf.getvalue()
