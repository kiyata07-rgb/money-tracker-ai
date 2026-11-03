import os
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

def build_tax_planning_workbook():
    wb = openpyxl.Workbook()
    # Remove default sheet
    wb.remove(wb.active)

    # Styles
    font_family = "Segoe UI"
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid") # Dark Slate Navy
    section_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    sub_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
    input_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid") # Warm Yellow for User Inputs
    formula_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    highlight_green = PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid") # Soft Emerald
    highlight_rose = PatternFill(start_color="FFE4E6", end_color="FFE4E6", fill_type="solid")
    accent_blue = PatternFill(start_color="E0F2FE", end_color="E0F2FE", fill_type="solid")

    font_title = Font(name=font_family, size=16, bold=True, color="FFFFFF")
    font_header = Font(name=font_family, size=11, bold=True, color="FFFFFF")
    font_bold = Font(name=font_family, size=11, bold=True, color="0F172A")
    font_bold_white = Font(name=font_family, size=11, bold=True, color="FFFFFF")
    font_normal = Font(name=font_family, size=10, color="1E293B")
    font_muted = Font(name=font_family, size=9, italic=True, color="64748B")
    font_kpi_num = Font(name=font_family, size=14, bold=True, color="0F172A")
    font_kpi_green = Font(name=font_family, size=14, bold=True, color="047857")

    thin_border_side = Side(style="thin", color="CBD5E1")
    thick_bottom_side = Side(style="medium", color="0F172A")
    double_bottom_side = Side(style="double", color="0F172A")

    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)
    total_border = Border(top=thin_border_side, bottom=double_bottom_side, left=thin_border_side, right=thin_border_side)

    align_center = Alignment(horizontal="center", vertical="center")
    align_left = Alignment(horizontal="left", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")
    align_wrap = Alignment(horizontal="left", vertical="center", wrap_text=True)

    num_fmt_currency = "#,##0.00"
    num_fmt_int = "#,##0"
    num_fmt_pct = "0.0%"

    # =========================================================================
    # SHEET 1: Tax Simulator (โปรแกรมจำลองคำนวณภาษีเงินได้บุคคลธรรมดา)
    # =========================================================================
    ws1 = wb.create_sheet(title="1_Tax_Simulator")
    ws1.views.sheetView[0].showGridLines = True

    # Title Banner
    ws1.merge_cells("A1:G2")
    t_cell = ws1["A1"]
    t_cell.value = "  📊 Money Tracker - โปรแกรมจำลองและวางแผนภาษีเงินได้บุคคลธรรมดา (ภ.ง.ด. 90/91)"
    t_cell.font = font_title
    t_cell.fill = header_fill
    t_cell.alignment = Alignment(horizontal="left", vertical="center")

    ws1["A3"] = "ช่องสีเหลืองอ่อน (  ) คือช่องที่ท่านสามารถกรอกตัวเลขรายได้และค่าลดหย่อนจริงได้ตามสะดวก ระบบจะคำนวณภาษีอัตโนมัติ"
    ws1["A3"].font = font_muted

    # Table Header
    headers_s1 = ["ลำดับ", "รายการคำนวณภาษี (Tax Item)", "เงื่อนไข / สิทธิประโยชน์ตามกฎหมาย (ปี 2567-2569)", "จำนวนเงิน (บาท)", "หักลดหย่อนได้จริง", "หมายเหตุระบบ", "สถานะ"]
    for col_idx, h in enumerate(headers_s1, 1):
        c = ws1.cell(row=5, column=col_idx, value=h)
        c.font = font_header
        c.fill = section_fill
        c.alignment = align_center
        c.border = cell_border

    # Group 1: รายได้พึงประเมิน (Assessable Income)
    row_data_s1 = [
        # (row, seq, name, rule, default_input, formula_deduct, note, is_input)
        (6, "1", "หมวดที่ 1: รายได้พึงประเมินทั้งปี (Assessable Income)", "มาตรา 40(1) - 40(8)", None, None, "รายได้ก่อนหักภาษี", False),
        (7, "1.1", "เงินเดือนรวมทั้งปี (Salary & Wages)", "มาตรา 40(1) ฐานเงินได้หลัก", 600000, "=D7", "ดึงจากยอดโอนเงินเดือน", True),
        (8, "1.2", "โบนัสประจำปี (Annual Bonus)", "มาตรา 40(1)", 100000, "=D8", "บันทึกในหมวดโบนัส", True),
        (9, "1.3", "ค่าจ้างฟรีแลนซ์ / รับจ้างทั่วไป (Freelance / Commission)", "มาตรา 40(2)", 50000, "=D9", "บันทึกในหมวดฟรีแลนซ์", True),
        (10, "1.4", "รายได้อื่นๆ (ดอกเบี้ย ปันผล กำไรธุรกิจ ฯลฯ)", "มาตรา 40(3) - 40(8)", 0, "=D10", "หมวดรายรับอื่นๆ", True),
        (11, "", "รวมเงินได้พึงประเมินทั้งปี (Total Income)", "", None, "=SUM(D7:D10)", "สูตรอัตโนมัติ", False),
        
        # Group 2: ค่าใช้จ่ายตามกฎหมาย
        (12, "2", "หมวดที่ 2: หักค่าใช้จ่ายตามกฎหมาย (Standard Expense Deduction)", "หักได้ 50% สูงสุดไม่เกิน 100,000 บาท", None, None, "", False),
        (13, "2.1", "ค่าใช้จ่ายเงินเดือนและฟรีแลนซ์ 40(1)+40(2)", "หัก 50% ของเงินได้ แต่รวมกันไม่เกิน 100,000 บาท", None, "=MIN(E11*0.5, 100000)", "คำนวณอัตโนมัติ", False),
        
        # Group 3: ค่าลดหย่อนส่วนตัวและครอบครัว
        (14, "3", "หมวดที่ 3: ค่าลดหย่อนส่วนตัวและครอบครัว (Personal & Family)", "สิทธิประโยชน์พื้นฐาน", None, None, "", False),
        (15, "3.1", "ค่าลดหย่อนผู้มีเงินได้ (ตนเอง)", "หักได้ทุกคนตามกฎหมาย", 60000, 60000, "สิทธิพื้นฐานอัตโนมัติ", False),
        (16, "3.2", "ค่าลดหย่อนคู่สมรส (ไม่มีเงินได้)", "จดทะเบียนสมรสและไม่มีรายได้", 0, "=D16", "หักได้ 60,000 บาท", True),
        (17, "3.3", "ค่าลดหย่อนบุตร (คนแรก 30,000 / คนที่สองเกิดตั้งแต่ปี 61 ได้ 60,000)", "บุตรชอบด้วยกฎหมาย", 0, "=D17", "กรอกยอดรวมของบุตร", True),
        (18, "3.4", "ค่าอุปการะเลี้ยงดูบิดามารดา (อายุ 60 ปีขึ้นไปและรายได้ไม่เกิน 30,000)", "คนละ 30,000 บาท สูงสุด 4 คน (120,000)", 30000, "=D18", "กรอกยอดตามจำนวนพ่อแม่", True),
        (19, "3.5", "ค่าอุปการะผู้พิการหรือทุพพลภาพ", "คนละ 60,000 บาท", 0, "=D19", "กรอกยอดถ้ามี", True),
        
        # Group 4: ประกันชีวิตและสุขภาพ
        (20, "4", "หมวดที่ 4: ประกันชีวิตและประกันสุขภาพ (Life & Health Insurance)", "ลดหย่อนตามที่จ่ายจริง", None, None, "", False),
        (21, "4.1", "เงินสมทบกองทุนประกันสังคม", "สูงสุดตามฐานเงินเดือน 9,000 บาท/ปี", 9000, "=MIN(D21, 9000)", "บันทึกในหมวดประกันสังคม", True),
        (22, "4.2", "เบี้ยประกันชีวิตทั่วไป + เงินฝากสงเคราะห์ชีวิต", "สูงสุดไม่เกิน 100,000 บาท (คุ้มครอง 10 ปีขึ้นไป)", 25000, "=MIN(D22, 100000)", "ตรวจจับจากสลิป/บิลประกัน", True),
        (23, "4.3", "เบี้ยประกันสุขภาพตนเอง", "สูงสุดไม่เกิน 25,000 บาท (และรวมกับ 4.2 ไม่เกิน 100,000)", 15000, "=MIN(D23, 25000, 100000-E22)", "ตรวจจับจากสลิปประกัน", True),
        (24, "4.4", "เบี้ยประกันสุขภาพบิดามารดา", "บิดามารดารายได้ไม่เกิน 30,000 บาท สูงสุด 15,000 บาท", 0, "=MIN(D24, 15000)", "กรอกตามจ่ายจริง", True),
        (25, "4.5", "เบี้ยประกันชีวิตแบบบำนาญ", "ลดหย่อนได้ 15% ไม่เกิน 200,000 บาท (รวมกลุ่มเกษียณไม่เกิน 500k)", 0, "=MIN(D25, E11*0.15, 200000)", "กรอกตามจ่ายจริง", True),
        
        # Group 5: กองทุนการออมและการลงทุนเพื่อการเกษียณ
        (26, "5", "หมวดที่ 5: การออมและการลงทุนเกษียณอายุ (Retirement & ESG)", "สิทธิประโยชน์ภาษีเพื่อการลงทุน", None, None, "", False),
        (27, "5.1", "กองทุนสำรองเลี้ยงชีพ (PVD) / กบข. / กอช.", "ลดหย่อนได้ 15% ของค่าจ้าง ไม่เกิน 500,000 บาท", 30000, "=MIN(D27, E11*0.15, 500000)", "หักผ่านสลิปเงินเดือน", True),
        (28, "5.2", "กองทุนรวมเพื่อการเลี้ยงชีพ (RMF)", "ไม่เกิน 30% ของเงินได้ (รวมกลุ่มเกษียณไม่เกิน 500k)", 50000, "=MIN(D28, E11*0.3, 500000-(E25+E27))", "บันทึกในหมวดกองทุน", True),
        (29, "5.3", "กองทุนรวมเพื่อการออม (SSF)", "ไม่เกิน 30% ของเงินได้ สูงสุด 200,000 บาท (รวมกลุ่มเกษียณไม่เกิน 500k)", 0, "=MIN(D29, E11*0.3, 200000, 500000-(E25+E27+E28))", "บันทึกในหมวด SSF", True),
        (30, "5.4", "กองทุนรวมไทยเพื่อความยั่งยืน (Thai ESG) *เกณฑ์ใหม่ 2567-2569*", "ไม่เกิน 30% ของเงินได้ สูงสุด 300,000 บาท (วงเงินแยกพิเศษ!)", 100000, "=MIN(D30, E11*0.3, 300000)", "🔥 สิทธิประโยชน์พิเศษ", True),
        
        # Group 6: อสังหาริมทรัพย์และกระตุ้นเศรษฐกิจ
        (31, "6", "หมวดที่ 6: อสังหาริมทรัพย์และนโยบายภาครัฐ (Property & Policies)", "ตามนโยบายรัฐบาล", None, None, "", False),
        (32, "6.1", "ดอกเบี้ยเงินกู้ยืมเพื่อซื้อ เช่าซื้อ หรือสร้างที่อยู่อาศัย", "ลดหย่อนตามจ่ายจริง สูงสุดไม่เกิน 100,000 บาท", 45000, "=MIN(D32, 100000)", "บันทึกในหมวดดอกเบี้ยบ้าน", True),
        
        # Subtotal Deductions Before Donation
        (33, "", "รวมค่าลดหย่อนก่อนบริจาค (Total Deductions Before Donations)", "", None, "=SUM(E15:E19)+SUM(E21:E25)+SUM(E27:E30)+E32", "สูตรอัตโนมัติ", False),
        (34, "", "เงินได้หลังหักค่าใช้จ่ายและค่าลดหย่อน (Income After Deductions)", "", None, "=MAX(0, E11-E13-E33)", "สูตรอัตโนมัติ", False),
        
        # Group 7: เงินบริจาค
        (35, "7", "หมวดที่ 7: เงินบริจาค (Donations)", "ลดหย่อนตามสัดส่วนที่กฎหมายกำหนด", None, None, "", False),
        (36, "7.1", "บริจาคเพื่อการศึกษา กีฬา โรงพยาบาลรัฐ (e-Donation 2 เท่า)", "หักได้ 2 เท่าของที่จ่ายจริง แต่ไม่เกิน 10% ของเงินได้หลังหักลดหย่อน", 5000, "=MIN(D36*2, E34*0.1)", "สิทธิประโยชน์ 2 เท่า", True),
        (37, "7.2", "เงินบริจาคทั่วไป (วัด มูลนิธิ สาธารณกุศล)", "หักได้ตามจ่ายจริง ไม่เกิน 10% ของเงินได้หลังหักลดหย่อน", 0, "=MIN(D37, E34*0.1-E36)", "บันทึกในหมวดทำบุญ/บริจาค", True),
        (38, "", "รวมเงินบริจาคที่หักได้จริง (Total Deductible Donations)", "", None, "=E36+E37", "สูตรอัตโนมัติ", False),

        # Net Taxable Income
        (39, "🎯", "เงินได้สุทธิเพื่อการคำนวณภาษี (Net Taxable Income)", "= รายได้ - ค่าใช้จ่าย - ค่าลดหย่อนรวม", None, "=MAX(0, E34-E38)", "ฐานคำนวณขั้นบันได", False),
    ]

    for r_idx, seq, name, rule, def_in, form_ded, note, is_input in row_data_s1:
        # Check if it's a section header
        if def_in is None and form_ded is None and not is_input and seq != "" and not seq.startswith("🎯"):
            ws1.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=7)
            cell = ws1.cell(row=r_idx, column=1, value=f"  {name} - {rule}")
            cell.font = font_bold_white
            cell.fill = sub_fill
            cell.alignment = align_left
            continue

        c1 = ws1.cell(row=r_idx, column=1, value=seq)
        c2 = ws1.cell(row=r_idx, column=2, value=name)
        c3 = ws1.cell(row=r_idx, column=3, value=rule)
        c4 = ws1.cell(row=r_idx, column=4, value=def_in)
        c5 = ws1.cell(row=r_idx, column=5, value=form_ded)
        c6 = ws1.cell(row=r_idx, column=6, value=note)
        c7 = ws1.cell(row=r_idx, column=7, value="พร้อมคำนวณ")

        c1.alignment = align_center
        c2.alignment = align_left
        c3.alignment = align_wrap
        c4.alignment = align_right
        c5.alignment = align_right
        c6.alignment = align_left
        c7.alignment = align_center

        for col in [c1, c2, c3, c4, c5, c6, c7]:
            col.border = cell_border
            col.font = font_normal

        if is_input:
            c4.fill = input_fill
            c4.font = font_bold
            c4.number_format = num_fmt_currency
        elif def_in is not None:
            c4.number_format = num_fmt_currency

        if form_ded is not None:
            c5.number_format = num_fmt_currency

        # Highlight important totals
        if r_idx in [11, 13, 33, 34, 38]:
            c2.font = font_bold
            c5.font = font_bold
            c5.fill = accent_blue
        elif r_idx == 39: # Net Taxable Income
            for col in [c1, c2, c3, c4, c5, c6, c7]:
                col.fill = highlight_green
                col.font = font_kpi_num
                col.border = total_border

    # =========================================================================
    # Summary & Tax Calculation Box (สูตรคำนวณขั้นบันได 8 ขั้น)
    # =========================================================================
    tax_calc_start = 41
    ws1.merge_cells(f"A{tax_calc_start}:G{tax_calc_start}")
    hdr_tax = ws1[f"A{tax_calc_start}"]
    hdr_tax.value = "  💰 สรุปผลการคำนวณภาษีและเปรียบเทียบภาษีที่ต้องชำระ (Tax Calculation Summary)"
    hdr_tax.font = font_bold_white
    hdr_tax.fill = section_fill
    hdr_tax.alignment = align_left

    calc_rows = [
        (42, "เงินได้สุทธิ (Net Taxable Income)", "=E39", "ฐานในการคำนวณภาษีแบบขั้นบันได", False),
        (43, "ภาษีคำนวณตามอัตราก้าวหน้า (Gross Tax Calculated)", 
         # Excel nested IF formula calculating full 8 progressive brackets from E42
         "=IF(E42<=150000, 0, "
         "IF(E42<=300000, (E42-150000)*0.05, "
         "IF(E42<=500000, 7500 + (E42-300000)*0.10, "
         "IF(E42<=750000, 27500 + (E42-500000)*0.15, "
         "IF(E42<=1000000, 65000 + (E42-750000)*0.20, "
         "IF(E42<=2000000, 115000 + (E42-1000000)*0.25, "
         "IF(E42<=5000000, 365000 + (E42-2000000)*0.30, "
         "1265000 + (E42-5000000)*0.35)))))))", 
         "อัตราภาษี 0% ถึง 35% ตามกฎหมายสรรพากร", False),
        (44, "หัก ภาษีหัก ณ ที่จ่าย ที่ถูกหักไว้แล้วระหว่างปี (Withholding Tax)", 22000, "กรอกยอดจากหนังสือรับรอง 50 ทวิ (ช่องสีเหลือง)", True),
        (45, "ยอดภาษีสุทธิที่ต้องชำระเพิ่ม / (หรือได้รับเงินคืน)", "=E43-E44", "ถ้าผลลัพธ์ติดลบ แสดงว่าจะได้รับเงินคืนภาษี!", False),
        (46, "อัตราภาษีที่แท้จริง (Effective Tax Rate)", "=IF(E11>0, E43/E11, 0)", "สัดส่วนภาษีที่จ่ายเทียบกับรายรับรวมทั้งปี", False),
        (47, "ฐานภาษีสูงสุดของคุณ (Marginal Tax Bracket)", 
         "=IF(E42<=150000, 0, IF(E42<=300000, 0.05, IF(E42<=500000, 0.10, IF(E42<=750000, 0.15, IF(E42<=1000000, 0.20, IF(E42<=2000000, 0.25, IF(E42<=5000000, 0.30, 0.35)))))))",
         "อัตราลดหย่อนต่อทุก 1 บาทที่ลงทุนเพิ่ม (เช่น Thai ESG)", False),
    ]

    for r_idx, label, formula_val, desc, is_in in calc_rows:
        ws1.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
        c_label = ws1.cell(row=r_idx, column=1, value=label)
        c_val = ws1.cell(row=r_idx, column=4, value="")
        c_res = ws1.cell(row=r_idx, column=5, value=formula_val)
        c_desc = ws1.cell(row=r_idx, column=6, value=desc)
        ws1.merge_cells(start_row=r_idx, start_column=6, end_row=r_idx, end_column=7)

        c_label.alignment = align_left
        c_label.font = font_bold
        c_res.alignment = align_right
        c_res.font = font_bold
        c_desc.alignment = align_left
        c_desc.font = font_muted

        for col_i in range(1, 8):
            ws1.cell(row=r_idx, column=col_i).border = cell_border

        if is_in:
            c_res.fill = input_fill
            c_res.number_format = num_fmt_currency
        elif r_idx in [42, 43]:
            c_res.number_format = num_fmt_currency
            c_res.fill = formula_fill
        elif r_idx == 45: # Net Tax Payable / Refund
            c_res.number_format = num_fmt_currency
            c_label.font = font_kpi_num
            c_res.font = font_kpi_green
            c_res.fill = highlight_green
            c_label.fill = highlight_green
        elif r_idx in [46, 47]:
            c_res.number_format = num_fmt_pct
            c_res.fill = accent_blue

    # What-If Optimization Simulator (คำนวณความคุ้มค่าเมื่อซื้อลดหย่อนเพิ่ม)
    opt_start = 49
    ws1.merge_cells(f"A{opt_start}:G{opt_start}")
    hdr_opt = ws1[f"A{opt_start}"]
    hdr_opt.value = "  💡 ระบบแนะนำการวางแผนภาษีอัจฉริยะ (AI Tax Optimization Simulator)"
    hdr_opt.font = font_bold_white
    hdr_opt.fill = sub_fill
    hdr_opt.alignment = align_left

    opt_rows = [
        (50, "ลองจำลองการลงทุนในกองทุน Thai ESG เพิ่มเติม (บาท):", 50000, "กรอกจำนวนเงินที่ต้องการทดลองลงทุนเพิ่ม (ช่องสีเหลือง)", True),
        (51, "ประหยัดภาษีได้ทันทีจากยอดลงทุนเพิ่มนี้:", "=E50*E47", "สูตร: ยอดลงทุน × ฐานภาษีสูงสุด (Marginal Tax Rate)", False),
        (52, "ผลตอบแทนทางภาษีคิดเป็นร้อยละ (Instant Tax Return):", "=E47", "คิดเป็นผลตอบแทนตั้งแต่วันแรกที่ซื้อกองทุน", False),
    ]

    for r_idx, label, f_val, desc, is_in in opt_rows:
        ws1.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
        c_label = ws1.cell(row=r_idx, column=1, value=label)
        c_res = ws1.cell(row=r_idx, column=5, value=f_val)
        c_desc = ws1.cell(row=r_idx, column=6, value=desc)
        ws1.merge_cells(start_row=r_idx, start_column=6, end_row=r_idx, end_column=7)

        c_label.alignment = align_left
        c_label.font = font_bold
        c_res.alignment = align_right
        c_res.font = font_bold
        c_desc.alignment = align_left
        c_desc.font = font_muted

        for col_i in range(1, 8):
            ws1.cell(row=r_idx, column=col_i).border = cell_border

        if is_in:
            c_res.fill = input_fill
            c_res.number_format = num_fmt_currency
        elif r_idx == 51:
            c_res.fill = highlight_green
            c_res.font = font_kpi_green
            c_res.number_format = num_fmt_currency
        elif r_idx == 52:
            c_res.fill = accent_blue
            c_res.number_format = num_fmt_pct

    # Column widths for Sheet 1
    col_widths_s1 = [8, 38, 48, 18, 20, 26, 14]
    for i, w in enumerate(col_widths_s1, 1):
        ws1.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # SHEET 2: Tax Deductions Guide (คู่มือค่าลดหย่อนภาษี 2567-2569 ครบวงจร)
    # =========================================================================
    ws2 = wb.create_sheet(title="2_Deductions_Guide")
    ws2.views.sheetView[0].showGridLines = True

    ws2.merge_cells("A1:F2")
    t2_cell = ws2["A1"]
    t2_cell.value = "  📚 สรุปหมวดหมู่ค่าลดหย่อนภาษีเงินได้บุคคลธรรมดา ปีภาษี 2567 - 2569"
    t2_cell.font = font_title
    t2_cell.fill = header_fill
    t2_cell.alignment = Alignment(horizontal="left", vertical="center")

    headers_s2 = ["หมวดหมู่หลัก", "รายการลดหย่อน", "วงเงินสูงสุดที่ลดหย่อนได้", "เงื่อนไขสำคัญตามกฎหมาย", "เอกสารหลักฐานที่ต้องใช้", "การตรวจจับของ Money Tracker"]
    for col_idx, h in enumerate(headers_s2, 1):
        c = ws2.cell(row=4, column=col_idx, value=h)
        c.font = font_header
        c.fill = section_fill
        c.alignment = align_center
        c.border = cell_border

    guide_items = [
        ("1. ส่วนตัวและครอบครัว", "ค่าลดหย่อนผู้มีเงินได้", "60,000 บาท", "สิทธิสำหรับผู้มีเงินได้ทุกคนโดยไม่มีเงื่อนไข", "บัตรประจำตัวประชาชน", "ตั้งค่าอัตโนมัติใน Profile"),
        ("1. ส่วนตัวและครอบครัว", "ค่าลดหย่อนคู่สมรส", "60,000 บาท", "คู่สมรสต้องจดทะเบียนสมรสถูกต้องตามกฎหมาย และต้องไม่มีเงินได้ในปีภาษี", "ทะเบียนสมรส", "กรอกข้อมูลในระบบตั้งค่า"),
        ("1. ส่วนตัวและครอบครัว", "ค่าลดหย่อนบุตร (ชอบด้วยกฎหมาย)", "30,000 บาท / คน", "บุตรอายุไม่เกิน 20 ปี หรือไม่เกิน 25 ปีและกำลังศึกษาอยู่ระดับอุดมศึกษา", "สูติบัตร หรือ ทะเบียนบ้าน", "กรอกจำนวนบุตร"),
        ("1. ส่วนตัวและครอบครัว", "ค่าลดหย่อนบุตรคนที่ 2 ขึ้นไป", "60,000 บาท / คน", "เฉพาะบุตรที่เกิดตั้งแต่ปี พ.ศ. 2561 เป็นต้นไป", "สูติบัตร", "กรอกจำนวนบุตรตามเกณฑ์"),
        ("1. ส่วนตัวและครอบครัว", "ค่าอุปการะเลี้ยงดูบิดามารดา", "30,000 บาท / คน", "บิดามารดาอายุ 60 ปีขึ้นไป และมีเงินได้ทั้งปีไม่เกิน 30,000 บาท (สูงสุด 4 คน 120k)", "แบบ ล.ย.01 และบัตร ปชช.", "กรอกข้อมูลใน Profile"),
        ("1. ส่วนตัวและครอบครัว", "ค่าอุปการะผู้พิการหรือทุพพลภาพ", "60,000 บาท / คน", "มีบัตรประจำตัวคนพิการ และระบุชื่อผู้มีเงินได้เป็นผู้ดูแลในบัตร", "บัตรประจำตัวคนพิการ", "กรอกข้อมูลใน Profile"),
        ("2. ประกันและคุ้มครอง", "กองทุนประกันสังคม", "ตามจ่ายจริง (สูงสุด 9,000 บาท)", "หัก 5% ของเงินเดือน สูงสุดเดือนละ 750 บาท (รวมทั้งปี 9,000 บาท)", "หนังสือรับรอง 50 ทวิ", "บันทึก 'ประกันสังคม' หรือจากสลิป"),
        ("2. ประกันและคุ้มครอง", "เบี้ยประกันชีวิตทั่วไป", "ไม่เกิน 100,000 บาท", "กรมธรรม์ต้องมีระยะเวลาคุ้มครองตั้งแต่ 10 ปีขึ้นไป กับบริษัทประกันในไทย", "หนังสือรับรองการชำระเบี้ย", "ตรวจจับอัตโนมัติจากสลิปโอนเงิน AIA/FWD/ไทยประกัน"),
        ("2. ประกันและคุ้มครอง", "เบี้ยประกันสุขภาพตนเอง", "ไม่เกิน 25,000 บาท", "เมื่อรวมกับประกันชีวิตทั่วไป ต้องไม่เกิน 100,000 บาท", "หนังสือรับรองการชำระเบี้ย", "ตรวจจับสลิปโอนค่าเบี้ยประกันสุขภาพ"),
        ("2. ประกันและคุ้มครอง", "เบี้ยประกันสุขภาพบิดามารดา", "ไม่เกิน 15,000 บาท", "บิดามารดาต้องมีเงินได้ทั้งปีไม่เกิน 30,000 บาท ไม่จำกัดอายุของบิดามารดา", "หนังสือรับรองการชำระเบี้ย", "บันทึกแท็ก 'ประกันสุขภาพพ่อแม่'"),
        ("2. ประกันและคุ้มครอง", "เบี้ยประกันชีวิตแบบบำนาญ", "15% ไม่เกิน 200,000 บาท", "จ่ายเงินบำนาญตั้งแต่อายุ 55-85 ปีขึ้นไป (เมื่อรวมกลุ่มเกษียณต้องไม่เกิน 500,000)", "หนังสือรับรองการชำระเบี้ย", "ตรวจจับจากสลิป/บิล"),
        ("3. การออมและการลงทุน", "กองทุนสำรองเลี้ยงชีพ (PVD) / กบข.", "15% ไม่เกิน 500,000 บาท", "หักสะสมจากค่าจ้างของลูกจ้างตามอัตราข้อบังคับกองทุน", "หนังสือรับรอง 50 ทวิ", "บันทึกแยกในสลิปเงินเดือน"),
        ("3. การออมและการลงทุน", "กองทุนรวมเพื่อการเลี้ยงชีพ (RMF)", "30% ไม่เกิน 500,000 บาท", "ต้องลงทุนต่อเนื่องอย่างน้อยปีละ 1 ครั้ง และถือครองจนถึงอายุ 55 ปีบริบูรณ์", "หนังสือรับรองการซื้อหน่วยลงทุน", "ตรวจจับสลิปซื้อกองทุน บลจ. ต่างๆ"),
        ("3. การออมและการลงทุน", "กองทุนรวมเพื่อการออม (SSF)", "30% ไม่เกิน 200,000 บาท", "ต้องถือครองหน่วยลงทุนไม่น้อยกว่า 10 ปีเต็ม นับจากวันที่ซื้อ", "หนังสือรับรองการซื้อหน่วยลงทุน", "ตรวจจับสลิปซื้อกองทุน SSF"),
        ("3. การออมและการลงทุน", "กองทุนรวมไทยเพื่อความยั่งยืน (Thai ESG)", "30% ไม่เกิน 300,000 บาท", "✨ กฎหมายใหม่ 2567-2569: วงเงินแยกพิเศษ 300,000 บาท ถือครองเพียง 5 ปีเต็ม!", "หนังสือรับรองการซื้อหน่วยลงทุน", "ตรวจจับสลิปซื้อ Thai ESG อัตโนมัติ"),
        ("4. อสังหาฯ และนโยบายรัฐ", "ดอกเบี้ยเงินกู้ยืมเพื่อที่อยู่อาศัย", "ตามจ่ายจริง ไม่เกิน 100,000 บาท", "กู้ยืมเพื่อซื้อ เช่าซื้อ หรือสร้างอาคารที่อยู่อาศัย โดยจำนองอาคารหรือที่ดินเป็นประกัน", "หนังสือรับรองดอกเบี้ยเงินกู้", "ตรวจจับสลิปชำระค่างวดบ้าน (ส่วนดอกเบี้ย)"),
        ("5. เงินบริจาค", "บริจาคเพื่อการศึกษา/กีฬา/รพ.รัฐ", "2 เท่าของที่จ่ายจริง (ไม่เกิน 10%)", "ต้องบริจาคผ่านระบบ e-Donation ของกรมสรรพากรเท่านั้น จึงจะได้สิทธิ 2 เท่า", "ข้อมูลบนระบบ e-Donation", "ตรวจจับสลิปสแกน QR e-Donation"),
        ("5. เงินบริจาค", "เงินบริจาคทั่วไป / ศาสนสถาน", "ตามจ่ายจริง (ไม่เกิน 10%)", "หักได้ตามจ่ายจริง แต่ไม่เกิน 10% ของเงินได้พึงประเมินหลังหักค่าใช้จ่ายและค่าลดหย่อน", "ใบเสร็จรับเงิน หรือ e-Donation", "ตรวจจับสลิปทำบุญ/บริจาคมูลนิธิ"),
    ]

    for r_idx, (cat, name, limit, rule, doc, ai_detect) in enumerate(guide_items, 5):
        c1 = ws2.cell(row=r_idx, column=1, value=cat)
        c2 = ws2.cell(row=r_idx, column=2, value=name)
        c3 = ws2.cell(row=r_idx, column=3, value=limit)
        c4 = ws2.cell(row=r_idx, column=4, value=rule)
        c5 = ws2.cell(row=r_idx, column=5, value=doc)
        c6 = ws2.cell(row=r_idx, column=6, value=ai_detect)

        c1.alignment = align_left
        c2.alignment = align_left
        c3.alignment = align_right
        c4.alignment = align_wrap
        c5.alignment = align_left
        c6.alignment = align_left

        c2.font = font_bold
        c3.font = font_bold

        for col in [c1, c2, c3, c4, c5, c6]:
            col.border = cell_border
            if not col.font.bold:
                col.font = font_normal

        if "Thai ESG" in name:
            c2.fill = highlight_green
            c3.fill = highlight_green

    col_widths_s2 = [22, 34, 30, 48, 30, 34]
    for i, w in enumerate(col_widths_s2, 1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # SHEET 3: Progressive Tax Rates (อัตราภาษีเงินได้บุคคลธรรมดาแบบก้าวหน้า)
    # =========================================================================
    ws3 = wb.create_sheet(title="3_Tax_Brackets")
    ws3.views.sheetView[0].showGridLines = True

    ws3.merge_cells("A1:F2")
    t3_cell = ws3["A1"]
    t3_cell.value = "  📈 ตารางโครงสร้างอัตราภาษีเงินได้บุคคลธรรมดาแบบขั้นบันได (Progressive Tax Rates)"
    t3_cell.font = font_title
    t3_cell.fill = header_fill
    t3_cell.alignment = Alignment(horizontal="left", vertical="center")

    headers_s3 = ["ขั้นที่", "ช่วงเงินได้สุทธิ (บาท)", "อัตราภาษี (%)", "ภาษีในแต่ละขั้น (บาท)", "ภาษีสะสมสูงสุดของขั้น (บาท)", "คำแนะนำกลยุทธ์ภาษี"]
    for col_idx, h in enumerate(headers_s3, 1):
        c = ws3.cell(row=4, column=col_idx, value=h)
        c.font = font_header
        c.fill = section_fill
        c.alignment = align_center
        c.border = cell_border

    bracket_data = [
        (1, "0 - 150,000", 0.0, 0, 0, "ได้รับการยกเว้นภาษีตามกฎหมาย (ไม่ต้องเสียภาษี)"),
        (2, "150,001 - 300,000", 0.05, 7500, 7500, "ฐาน 5%: การลดหย่อนทุก 10,000 บาท จะประหยัดภาษีได้ 500 บาท"),
        (3, "300,001 - 500,000", 0.10, 20000, 27500, "ฐาน 10%: เริ่มคุ้มค่ามากสำหรับการออมใน Thai ESG หรือ RMF"),
        (4, "500,001 - 750,000", 0.15, 37500, 65000, "ฐาน 15%: ลงทุน Thai ESG 100,000 ได้คืนภาษีทันที 15,000 บาท"),
        (5, "750,001 - 1,000,000", 0.20, 50000, 115000, "ฐาน 20%: ควรบริหารวงเงินลดหย่อนกลุ่มเกษียณและประกันให้เต็มพิกัด"),
        (6, "1,000,001 - 2,000,000", 0.25, 250000, 365000, "ฐาน 25%: ผลตอบแทนทางภาษีสูงถึง 25% ของยอดลงทุนลดหย่อน"),
        (7, "2,000,001 - 5,000,000", 0.30, 900000, 1265000, "ฐาน 30%: วางแผนภาษีร่วมกับดอกเบี้ยบ้านและเงินบริจาค 2 เท่า"),
        (8, "เกิน 5,000,000 บาทขึ้นไป", 0.35, "ตามส่วนเกิน", "ไม่จำกัด", "ฐานสูงสุด 35%: ปรึกษาผู้เชี่ยวชาญการเงินและวางแผนโครงสร้างรายได้"),
    ]

    for r_idx, (b_no, b_range, b_rate, b_max, b_cum, b_strat) in enumerate(bracket_data, 5):
        c1 = ws3.cell(row=r_idx, column=1, value=b_no)
        c2 = ws3.cell(row=r_idx, column=2, value=b_range)
        c3 = ws3.cell(row=r_idx, column=3, value=b_rate)
        c4 = ws3.cell(row=r_idx, column=4, value=b_max)
        c5 = ws3.cell(row=r_idx, column=5, value=b_cum)
        c6 = ws3.cell(row=r_idx, column=6, value=b_strat)

        c1.alignment = align_center
        c2.alignment = align_center
        c3.alignment = align_right
        c4.alignment = align_right
        c5.alignment = align_right
        c6.alignment = align_left

        c2.font = font_bold
        c3.font = font_bold
        c3.number_format = num_fmt_pct
        if isinstance(b_max, (int, float)):
            c4.number_format = num_fmt_currency
        if isinstance(b_cum, (int, float)):
            c5.number_format = num_fmt_currency

        for col in [c1, c2, c3, c4, c5, c6]:
            col.border = cell_border
            if not col.font.bold:
                col.font = font_normal

    col_widths_s3 = [10, 26, 16, 22, 26, 55]
    for i, w in enumerate(col_widths_s3, 1):
        ws3.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # SHEET 4: System Architecture & Feature Roadmap (แผนการพัฒนาระบบ Money Tracker)
    # =========================================================================
    ws4 = wb.create_sheet(title="4_Feature_Roadmap")
    ws4.views.sheetView[0].showGridLines = True

    ws4.merge_cells("A1:F2")
    t4_cell = ws4["A1"]
    t4_cell.value = "  🚀 แผนงานและสถาปัตยกรรมระบบคำนวณภาษีอัตโนมัติ (Money Tracker Tax Module Roadmap)"
    t4_cell.font = font_title
    t4_cell.fill = header_fill
    t4_cell.alignment = Alignment(horizontal="left", vertical="center")

    headers_s4 = ["ระยะการพัฒนา (Phase)", "ฟีเจอร์หลัก (Key Features)", "รายละเอียดทางเทคนิค (Technical Implementation)", "ช่องทางใช้งาน", "เป้าหมายและผลลัพธ์ (Deliverables)", "สถานะ"]
    for col_idx, h in enumerate(headers_s4, 1):
        c = ws4.cell(row=4, column=col_idx, value=h)
        c.font = font_header
        c.fill = section_fill
        c.alignment = align_center
        c.border = cell_border

    roadmap_items = [
        ("Phase 1: Foundations", "Auto Tax Category Tagging", "เพิ่มฟิลด์ `tax_deductible_category` ใน Transactions พร้อม Regex & Gemini AI OCR ตรวจจับสลิปประกัน, กองทุน, ดอกเบี้ยบ้าน", "LINE Bot & Dashboard", "สลิปที่เกี่ยวข้องถูกแท็กเป็นรายการลดหย่อนภาษีทันทีที่บันทึก", "📐 วางโครงสร้างแล้ว"),
        ("Phase 1: Foundations", "Tax Profile Settings", "หน้าจอตั้งค่าสิทธิลดหย่อนส่วนตัว (คู่สมรส, จำนวนบุตร, บิดามารดา, สิทธิประกันสังคม)", "Dashboard Modal", "ผู้ใช้บันทึกข้อมูลพื้นฐานครั้งเดียว ระบบจำค่าไว้คำนวณทั้งปี", "📐 ออกแบบแล้ว"),
        ("Phase 2: Live Estimator", "Real-time Tax Estimator Card", "การ์ดสรุปภาษีบนหน้า Dashboard คำนวณเงินได้สะสม หักลดหย่อน และแสดงประมาณการภาษีที่ต้องจ่าย/ได้คืนสดๆ", "Dashboard Widget", "เห็นตัวเลขภาษีเคลื่อนไหวทุกครั้งที่บันทึกรายได้หรือค่าใช้จ่าย", "🔄 แผนงานถัดไป"),
        ("Phase 2: Live Estimator", "Tax Deduction Progress Bars", "แถบแสดงความคืบหน้าค่าลดหย่อนแต่ละหมวด เช่น Thai ESG (ใช้ไปแล้ว 50k / 300k เหลือสิทธิ 250k)", "Dashboard Analytics", "ผู้ใช้ทราบทันทีว่าหมวดไหนยังมีสิทธิลดหย่อนเหลืออยู่บ้าง", "🔄 แผนงานถัดไป"),
        ("Phase 3: Smart AI Advisor", "Year-End Tax Optimizer Coach", "AI สรุปสิทธิลดหย่อนปลายปี (พ.ย. - ธ.ค.) วิเคราะห์ว่าซื้อ Thai ESG หรือ RMF เพิ่มอีกเท่าไรจึงจะคุ้มค่าที่สุด", "LINE Push Notification", "แจ้งเตือนเชิงรุกผ่าน LINE เช่น 'ซื้อ Thai ESG อีก 30,000 บ. ประหยัดภาษีเพิ่ม 4,500 บ.'", "💡 แผนระยะกลาง"),
        ("Phase 3: Smart AI Advisor", "Tax Simulator & What-If Tool", "เครื่องมือจำลองตัวเลขบนเว็บ ปรับตัวเลขรายได้และกองทุนเพื่อดูผลลัพธ์ภาษีแบบโต้ตอบ (Interactive)", "Dashboard Tool", "จำลองสถานการณ์ก่อนตัดสินใจซื้อประกันหรือกองทุนจริง", "💡 แผนระยะกลาง"),
        ("Phase 4: Compliance & Vault", "Tax Documents Vault", "คลังจัดเก็บรูปสลิปและเอกสาร 50 ทวิ ใบเสร็จเบี้ยประกัน พร้อมป้ายกำกับแยกตามปีภาษี", "Dashboard Vault", "รวมเอกสารทั้งหมดไว้ในที่เดียว ไม่ต้องค้นหาเมื่อถึงเวลายื่นภาษี", "🚀 แผนระยะยาว"),
        ("Phase 4: Compliance & Vault", "ภ.ง.ด. 90/91 Summary Export", "ส่งออกรายงานสรุปตัวเลขตามช่องของแบบยื่นภาษี ภ.ง.ด. 90/91 ของกรมสรรพากร (PDF / Excel)", "Export PDF / Excel", "นำตัวเลขไปกรอกบนเว็บไซต์ e-Filing ของกรมสรรพากรได้ทันทีใน 5 นาที", "🚀 แผนระยะยาว"),
    ]

    for r_idx, (ph, feat, tech, ch, deliv, st) in enumerate(roadmap_items, 5):
        c1 = ws4.cell(row=r_idx, column=1, value=ph)
        c2 = ws4.cell(row=r_idx, column=2, value=feat)
        c3 = ws4.cell(row=r_idx, column=3, value=tech)
        c4 = ws4.cell(row=r_idx, column=4, value=ch)
        c5 = ws4.cell(row=r_idx, column=5, value=deliv)
        c6 = ws4.cell(row=r_idx, column=6, value=st)

        c1.alignment = align_center
        c2.alignment = align_left
        c3.alignment = align_wrap
        c4.alignment = align_center
        c5.alignment = align_wrap
        c6.alignment = align_center

        c2.font = font_bold
        c1.font = font_bold

        for col in [c1, c2, c3, c4, c5, c6]:
            col.border = cell_border
            if not col.font.bold:
                col.font = font_normal

    # Proposed Database Schema Specification
    schema_start = 15
    ws4.merge_cells(f"A{schema_start}:F{schema_start}")
    hdr_sch = ws4[f"A{schema_start}"]
    hdr_sch.value = "  🗄️ โครงสร้างฐานข้อมูลที่เสนอสำหรับระบบภาษี (Proposed Database Schema)"
    hdr_sch.font = font_bold_white
    hdr_sch.fill = section_fill
    hdr_sch.alignment = align_left

    headers_sch = ["Table Name", "Column Name", "Data Type", "Constraints", "Description", "Example Value"]
    for col_idx, h in enumerate(headers_sch, 1):
        c = ws4.cell(row=schema_start+1, column=col_idx, value=h)
        c.font = font_header
        c.fill = sub_fill
        c.alignment = align_center
        c.border = cell_border

    db_rows = [
        ("tax_profiles", "user_id", "VARCHAR(100)", "PRIMARY KEY, FK(users.id)", "รหัสผู้ใช้งาน", "'U12345678'"),
        ("tax_profiles", "tax_year", "INTEGER", "PRIMARY KEY", "ปีภาษี พ.ศ. หรือ ค.ศ.", "2026"),
        ("tax_profiles", "has_spouse", "BOOLEAN", "DEFAULT FALSE", "มีคู่สมรสไม่มีเงินได้หรือไม่", "FALSE"),
        ("tax_profiles", "num_children_normal", "INTEGER", "DEFAULT 0", "จำนวนบุตรคนแรก (ลดหย่อน 30k)", "1"),
        ("tax_profiles", "num_children_2018_onwards", "INTEGER", "DEFAULT 0", "จำนวนบุตรคนที่ 2 ขึ้นไปเกิดปี 61+ (ลดหย่อน 60k)", "1"),
        ("tax_profiles", "num_parents", "INTEGER", "DEFAULT 0", "จำนวนบิดามารดาที่เลี้ยงดู (ลดหย่อนคนละ 30k)", "2"),
        ("tax_profiles", "withholding_tax_accumulated", "FLOAT", "DEFAULT 0.0", "ภาษีหัก ณ ที่จ่ายสะสมทั้งปี", "24000.00"),
        ("tax_deduction_items", "id", "INTEGER", "PRIMARY KEY AUTOINCREMENT", "รหัสรายการลดหย่อน", "1"),
        ("tax_deduction_items", "transaction_id", "INTEGER", "FK(transactions.id), NULLABLE", "เชื่อมโยงกับธุรกรรมจริง", "1052"),
        ("tax_deduction_items", "category_code", "VARCHAR(50)", "NOT NULL", "รหัสหมวดลดหย่อน (e.g. THAI_ESG, LIFE_INS, HOME_LOAN)", "'THAI_ESG'"),
        ("tax_deduction_items", "amount", "FLOAT", "NOT NULL", "ยอดเงินที่จ่ายจริง", "50000.00"),
        ("tax_deduction_items", "allowed_deduction", "FLOAT", "NOT NULL", "ยอดที่คำนวณหักลดหย่อนได้ตามเพดานกฎหมาย", "50000.00"),
    ]

    for idx, (tname, cname, dtype, cons, desc, ex) in enumerate(db_rows, schema_start+2):
        c1 = ws4.cell(row=idx, column=1, value=tname)
        c2 = ws4.cell(row=idx, column=2, value=cname)
        c3 = ws4.cell(row=idx, column=3, value=dtype)
        c4 = ws4.cell(row=idx, column=4, value=cons)
        c5 = ws4.cell(row=idx, column=5, value=desc)
        c6 = ws4.cell(row=idx, column=6, value=ex)

        c1.alignment = align_left
        c2.alignment = align_left
        c3.alignment = align_center
        c4.alignment = align_left
        c5.alignment = align_left
        c6.alignment = align_left

        c2.font = font_bold
        for col in [c1, c2, c3, c4, c5, c6]:
            col.border = cell_border
            if not col.font.bold:
                col.font = font_normal

    col_widths_s4 = [22, 28, 45, 22, 45, 18]
    for i, w in enumerate(col_widths_s4, 1):
        ws4.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # SHEET 5: AI Prompts & Categorization Rules (กฎจำแนกรายการลดหย่อนสำหรับ Gemini AI)
    # =========================================================================
    ws5 = wb.create_sheet(title="5_AI_Tax_Prompts")
    ws5.views.sheetView[0].showGridLines = True

    ws5.merge_cells("A1:E2")
    t5_cell = ws5["A1"]
    t5_cell.value = "  🤖 กฎการจำแนกหมวดหมู่ลดหย่อนภาษีอัตโนมัติด้วย AI (Gemini AI Tax Classifier)"
    t5_cell.font = font_title
    t5_cell.fill = header_fill
    t5_cell.alignment = Alignment(horizontal="left", vertical="center")

    headers_s5 = ["หมวดหมู่ลดหย่อน (Tax Category)", "คำสำคัญที่ตรวจจับ (Keywords & Triggers)", "ตัวอย่างข้อความผู้ใช้ / ชื่อในสลิป", "การแมปหมวดหมู่ในระบบ", "ข้อควรระวังในการประมวลผล"]
    for col_idx, h in enumerate(headers_s5, 1):
        c = ws5.cell(row=4, column=col_idx, value=h)
        c.font = font_header
        c.fill = section_fill
        c.alignment = align_center
        c.border = cell_border

    ai_rules = [
        ("กองทุน Thai ESG", "Thai ESG, TESG, ไทยเพื่อความยั่งยืน, กองทุนยั่งยืน", "ซื้อ Thai ESG SCB 50000, TESG-K-BANK 20000", "การลงทุน -> THAI_ESG", "ต้องแยกวงเงินออกจาก RMF/SSF (เพดาน 300,000)"),
        ("กองทุน RMF", "RMF, เพื่อการเลี้ยงชีพ, บำนาญกองทุน", "ซื้อ RMF บัวหลวง 30000, KTAM RMF 15000", "การลงทุน -> RMF", "นับรวมในเพดาน 500,000 ร่วมกับ PVD และบำนาญ"),
        ("กองทุน SSF", "SSF, เพื่อการออม, ซูเปอร์เซฟวิ่ง", "ซื้อ SCB SSF 20000, K-SSF 10000", "การลงทุน -> SSF", "เพดานไม่เกิน 200,000 และนับรวมกลุ่มเกษียณ"),
        ("ประกันชีวิตทั่วไป", "เบี้ยประกันชีวิต, AIA, FWD, เมืองไทยประกันชีวิต, อลิอันซ์, ไทยประกัน", "จ่ายเบี้ย AIA 25000, ตัดบัตร FWD 3200", "ประกัน -> LIFE_INSURANCE", "ตรวจระยะเวลาคุ้มครองว่าถึง 10 ปีหรือไม่"),
        ("ประกันสุขภาพ", "เบี้ยประกันสุขภาพ, ค่าประกันสุขภาพ, Bupa, Cigna, เหมาจ่ายสุขภาพ", "จ่ายค่าเบี้ยประกันสุขภาพกรุงเทพประกันภัย 12000", "ประกัน -> HEALTH_INSURANCE", "เพดานไม่เกิน 25,000 และรวมกับชีวิตไม่เกิน 100,000"),
        ("ดอกเบี้ยบ้าน", "ดอกเบี้ยบ้าน, ค่างวดบ้าน (ดอกเบี้ย), ธอส, สินเชื่อเคหะ", "จ่ายดอกเบี้ยบ้าน SCB 8500, ชำระหนี้บ้าน ธอส.", "ที่อยู่อาศัย -> HOME_LOAN_INTEREST", "เฉพาะส่วนดอกเบี้ย ไม่รวมเงินต้น"),
        ("เงินสมทบประกันสังคม", "ประกันสังคม, ม.33, หักปกส, สมทบประกันสังคม", "หักประกันสังคม 750, ประกันสังคม ม.33", "ค่าใช้จ่ายประจำ -> SOCIAL_SECURITY", "เพดานปีละ 9,000 บาท"),
        ("เงินบริจาค 2 เท่า", "บริจาคโรงเรียน, รพ.รัฐ, กาชาด, ศิริราช, รามาธิบดี, e-Donation", "บริจาค รพ.ศิริราช 2000, ทำบุญสร้างอาคารเรียน 5000", "บริจาค -> DONATION_DOUBLE", "สิทธิลดหย่อน 2 เท่าแต่ไม่เกิน 10%"),
        ("เงินบริจาคทั่วไป", "ทำบุญ, ถวายวัด, บริจาคมูลนิธิ, ผ้าป่า, กฐิน", "ทำบุญวัดพระแก้ว 500, บริจาคมูลนิธิกระจกเงา 1000", "บริจาค -> DONATION_GENERAL", "หักตามจ่ายจริงไม่เกิน 10%"),
    ]

    for r_idx, (cat, kw, ex, map_cat, caution) in enumerate(ai_rules, 5):
        c1 = ws5.cell(row=r_idx, column=1, value=cat)
        c2 = ws5.cell(row=r_idx, column=2, value=kw)
        c3 = ws5.cell(row=r_idx, column=3, value=ex)
        c4 = ws5.cell(row=r_idx, column=4, value=map_cat)
        c5 = ws5.cell(row=r_idx, column=5, value=caution)

        c1.alignment = align_left
        c2.alignment = align_wrap
        c3.alignment = align_wrap
        c4.alignment = align_center
        c5.alignment = align_wrap

        c1.font = font_bold
        for col in [c1, c2, c3, c4, c5]:
            col.border = cell_border
            if not col.font.bold:
                col.font = font_normal

    col_widths_s5 = [24, 38, 38, 28, 45]
    for i, w in enumerate(col_widths_s5, 1):
        ws5.column_dimensions[get_column_letter(i)].width = w

    # Ensure output directory exists
    output_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "app", "static", "downloads")
    os.makedirs(output_dir, exist_ok=True)
    out_path = os.path.join(output_dir, "thai_tax_planning_money_tracker.xlsx")
    wb.save(out_path)
    print(f"[SUCCESS] Excel Tax Planning file created successfully at:\n{out_path}")
    return out_path

if __name__ == "__main__":
    build_tax_planning_workbook()

