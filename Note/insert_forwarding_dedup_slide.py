#!/usr/bin/env python3
"""
Chèn nội dung Chuyển tiếp (Forwarding) & Chống trùng lặp (Dedup) vào WSN.pptx
theo đúng template Slide 20 (2 thẻ bo góc viền xanh, footer HUST, tiêu đề đỏ)
và giữ Slide phát hiện mất nút (T6 / FR-05) ở slide ngay kế tiếp.

Cách chạy:
    pip install python-pptx
    python "D:\\Studyspace\\WSN\\Note\\insert_forwarding_dedup_slide.py"

Output:
    D:\\Downloads\\WSN_updated.pptx  (không ghi đè file gốc WSN.pptx)
"""

from copy import deepcopy
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

INPUT_PPTX = Path(r"D:\Downloads\WSN.pptx")
OUTPUT_PPTX = Path(r"D:\Downloads\WSN_updated.pptx")

# Màu bám sát template Slide 20 & Slide 22
RED_TITLE = RGBColor(0xC0, 0x00, 0x00)
GOLD_KICKER = RGBColor(0xD4, 0xA0, 0x00)
GREEN_BORDER = RGBColor(0x6B, 0xA0, 0x46)
TEXT_DARK = RGBColor(0x11, 0x11, 0x11)
TEXT_RED = RGBColor(0xE0, 0x10, 0x10)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)


def move_slide(prs: Presentation, old_index: int, new_index: int) -> None:
    """Di chuyển slide trong danh sách slide của bài thuyết trình."""
    xml_slides = prs.slides._sldIdLst
    slides = list(xml_slides)
    el = slides[old_index]
    xml_slides.remove(el)
    xml_slides.insert(new_index, el)


def add_rounded_card(slide, left, top, width, height, title_text, bullets):
    """Tạo thẻ bo góc viền xanh giống hệt Slide 20."""
    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    card.adjustments[0] = 0.06
    card.fill.solid()
    card.fill.fore_color.rgb = WHITE
    card.line.color.rgb = GREEN_BORDER
    card.line.width = Pt(1.5)
    card.shadow.inherit = True

    tf = card.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.28)
    tf.margin_right = Inches(0.25)
    tf.margin_top = Inches(0.22)
    tf.margin_bottom = Inches(0.18)

    # Tiêu đề thẻ
    p_title = tf.paragraphs[0]
    p_title.space_after = Pt(8)
    r_title = p_title.add_run()
    r_title.text = title_text
    r_title.font.name = "Arial"
    r_title.font.size = Pt(16)
    r_title.font.bold = True
    r_title.font.color.rgb = TEXT_DARK

    # Các ý bullet (hỗ trợ tô đỏ cụm nhấn mạnh)
    for segments in bullets:
        p = tf.add_paragraph()
        p.space_after = Pt(7)
        p.line_spacing = 1.18
        for txt, is_bold, is_red in segments:
            r = p.add_run()
            r.text = txt
            r.font.name = "Arial"
            r.font.size = Pt(14)
            r.font.bold = is_bold
            r.font.color.rgb = TEXT_RED if is_red else TEXT_DARK


def clone_background_and_chrome(src_slide, dst_slide):
    """Sao chép nền, sóng trang trí và footer HUST từ Slide 20 (bỏ 2 thẻ nội dung cũ)."""
    # Copy các shape nền/footer/kicker/sóng (loại trừ 2 rounded rectangle cũ)
    for shp in src_slide.shapes:
        if shp.shape_type == MSO_SHAPE.ROUNDED_RECTANGLE:
            continue
        # Bỏ hộp tiêu đề cũ để viết lại tiêu đề mới chuẩn xác
        if shp.has_text_frame and "Lược đồ Địa chỉ" in shp.text_frame.text:
            continue
        new_el = deepcopy(shp._element)
        dst_slide.shapes._spTree.insert_element_before(new_el, "p:extLst")


def main():
    if not INPUT_PPTX.exists():
        raise FileNotFoundError(f"Không tìm thấy file: {INPUT_PPTX}")

    prs = Presentation(str(INPUT_PPTX))
    if len(prs.slides) < 22:
        raise RuntimeError(f"File chỉ có {len(prs.slides)} slide, không đủ đến Slide 22.")

    # Slide 20 (index 19) dùng làm mẫu template có 2 thẻ bo góc + footer HUST
    src_template_slide = prs.slides[19]
    slide_22 = prs.slides[21]

    # Tạo slide mới dùng cùng slide_layout với Slide 20
    new_slide = prs.slides.add_slide(src_template_slide.slide_layout)

    # Xóa placeholder mặc định của layout nếu có
    for shp in list(new_slide.shapes):
        sp = shp._element
        sp.getparent().remove(sp)

    # Sao chép toàn bộ nền/kicker/sóng/footer HUST từ Slide 20
    clone_background_and_chrome(src_template_slide, new_slide)

    # Cập nhật số trang trên footer slide mới thành "22" và Slide 22 cũ thành "23"
    for shp in new_slide.shapes:
        if shp.has_text_frame and shp.text_frame.text.strip() == "20":
            shp.text_frame.paragraphs[0].runs[0].text = "22"
    for shp in slide_22.shapes:
        if shp.has_text_frame and shp.text_frame.text.strip() == "22":
            shp.text_frame.paragraphs[0].runs[0].text = "23"
        # Đổi tiêu đề Slide 22 cũ cho khớp đúng nội dung Phát hiện mất nút
        if shp.has_text_frame and "Chuyển tiếp" in shp.text_frame.text:
            p = shp.text_frame.paragraphs[0]
            if p.runs:
                p.runs[0].text = "Phát hiện Mất nút & Khôi phục Tuyến (T6 / FR-05)"
                for extra in p.runs[1:]:
                    extra.text = ""

    # Tiêu đề đỏ giống Slide 20
    title_box = new_slide.shapes.add_textbox(
        Inches(0.45), Inches(0.68), Inches(12.2), Inches(0.75)
    )
    tf_t = title_box.text_frame
    tf_t.word_wrap = True
    p_t = tf_t.paragraphs[0]
    r_t = p_t.add_run()
    r_t.text = "Cơ chế Chuyển tiếp (Forwarding) & Chống trùng lặp (Dedup)"
    r_t.font.name = "Arial"
    r_t.font.size = Pt(26)
    r_t.font.bold = True
    r_t.font.color.rgb = RED_TITLE

    # Thẻ 1 (trái): Forwarding & Chống vòng lặp
    add_rounded_card(
        new_slide,
        left=Inches(0.65),
        top=Inches(1.85),
        width=Inches(5.85),
        height=Inches(4.15),
        title_text="1. CHUYỂN TIẾP & CHỐNG VÒNG LẶP (FORWARDING)",
        bullets=[
            [("▸ Kiểm tra nhánh con: ", True, False),
             ("wsn_addr_is_child_of_relay(src_id, RELAY_ID)", True, False),
             (" — gói sai nhánh ", False, False),
             ("bị drop ngay.", True, True)],
            [("▸ Giới hạn bước nhảy: ", True, False),
             ("hop_in >= WSN_MAX_HOPS (3)", True, False),
             (" → loại gói chống vòng lặp.", False, False)],
            [("▸ Cập nhật gói trước khi gửi Gateway: ", True, False),
             ("sender_id = RELAY_ID", True, False),
             (" và tăng ", False, False),
             ("hop_count + 1", True, False),
             (".", False, False)],
            [("▸ Chuyển tiếp UDP lên ", False, False),
             ("192.168.4.1:5000", True, False),
             (" với timeout chờ ACK ", False, False),
             ("FWD_ACK_TIMEOUT_MS = 500 ms", True, False),
             (".", False, False)],
            [("▸ Trả ACK 13B (hoặc STOP_ACK 9B) về đúng Leaf gửi.", False, False)],
        ],
    )

    # Thẻ 2 (phải): Dedup 2 tầng (FR-03)
    add_rounded_card(
        new_slide,
        left=Inches(6.80),
        top=Inches(1.85),
        width=Inches(5.85),
        height=Inches(4.15),
        title_text="2. CHỐNG TRÙNG LẶP 2 TẦNG (DEDUP · FR-03)",
        bullets=[
            [("▸ Khoá định danh gói: bộ 3 ", False, False),
             ("(src_id, run_id, seq)", True, False),
             (" — tách biệt theo từng nút và phiên đo.", False, False)],
            [("▸ Tầng Relay (", False, False),
             ("relay_dedup", True, False),
             (", bảng ", False, False),
             ("8 slot", True, False),
             ("): trùng gói → ", False, False),
             ("không forward lại", True, True),
             (" lên GW, vẫn tự trả ", False, False),
             ("dup_ack 13B", True, False),
             (" để Leaf dừng gửi lại.", False, False)],
            [("▸ Chỉ ghi vào ", False, False),
             ("relay_dedup", True, False),
             (" sau khi nhận ACK hợp lệ từ Gateway.", False, False)],
            [("▸ Tầng Gateway: kiểm tra trùng trước khi log UART và mirror UDP về Dashboard.", False, False)],
            [("▸ Kết quả: tránh đếm trùng PDR và giảm tải kênh Wi-Fi 2,4 GHz.", False, False)],
        ],
    )

    # Chèn slide mới ngay trước Slide 22 cũ (tức là vị trí Slide 22 mới)
    move_slide(prs, len(prs.slides) - 1, 21)

    prs.save(str(OUTPUT_PPTX))
    print(f"Đã tạo thành công: {OUTPUT_PPTX}")
    print("Tổng số slide mới:", len(prs.slides))
    print("Lưu ý: cập nhật lại số trang trên Slide 23–30 và Mục lục (Slide 5) nếu cần.")


if __name__ == "__main__":
    main()
