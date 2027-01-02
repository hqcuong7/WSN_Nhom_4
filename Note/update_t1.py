from docx import Document
from pathlib import Path
from docx.shared import Cm,Pt
from docx.table import Table
from copy import deepcopy
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
f=next(Path('Note').glob('Báo*.docx'))
d=Document(f)
P,T=d.paragraphs,d.tables
def para(i,s='',b=False,cap=False):
 p=P[i].insert_paragraph_before()
 r=p.add_run(s);r.bold=b;r.italic=cap;r.font.name='Times New Roman';r.font.size=Pt(10 if cap else 11)
 if cap:p.alignment=1
 a=p.paragraph_format;a.space_after=Pt(4);a.space_before=Pt(2);a.keep_with_next=b;a.keep_together=True
 return p
def pic(i,files,w,label):
 p=para(i);p.alignment=1;p.paragraph_format.keep_with_next=True;p.paragraph_format.line_spacing=1.0
 for j,file in enumerate(files):
  if j:p.add_run('  ')
  p.add_run().add_picture(file,width=Cm(w))
 para(i,label,cap=True)
def fill(t,i,vals,start=0):
 row=t.rows[i];row._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))
 for c,s in zip(row.cells[start:],vals):
  p=c.paragraphs[0]
  for h in p._p.findall(qn('w:hyperlink')):p._p.remove(h)
  for r in p.runs:r.text=''
  r=p.runs[0] if p.runs else p.add_run()
  r.text=s;r.font.name='Times New Roman';r.font.size=Pt(10);r.bold=i==0
  p.paragraph_format.space_after=Pt(2);p.paragraph_format.space_before=Pt(2);p.paragraph_format.line_spacing=1.0
for i in [197,216]:P[i]._p.getparent().remove(P[i]._p)
para(198,'T1. Đối chiếu ba cảm biến SHT30',True)
para(198,'Ngày 02/01/2027, nhóm đặt ba đầu đo SHT30 sát nhau và dùng một ESP32-C6 đọc cả ba cảm biến trong mỗi lượt. Bo mạch gửi dữ liệu qua UART, không dùng Wi-Fi. Từ 01:57:59 đến 02:01:16, cả 100 lượt đều có đủ ba cặp giá trị nhiệt độ và độ ẩm hợp lệ theo CRC-8.')
pic(198,['T1/T1_setup.jpg'],10,'Hình 5.1. Ba đầu đo SHT30 nối với ESP32-C6 qua ba cặp chân I²C riêng.')
para(198,'Bảng 5.1. Trung bình, độ lệch chuẩn mẫu (SD) và độ lệch lớn nhất so với trung bình ba đầu đo',True)
t=d.add_table(rows=4,cols=5);P[198]._p.addprevious(t._tbl)
t._tbl.tblPr.append(deepcopy(T[25]._tbl.tblPr.find(qn('w:tblBorders'))))
for i,s in enumerate(['Đầu đo|T ± SD (°C)|Max |RH ± SD (%RH)|Max RH','S1|22,87 ± 0,171|0,14|63,12 ± 0,330|1,11','S2|22,73 ± 0,222|0,09|61,85 ± 0,577|0,95','S3|22,72 ± 0,174|0,09|62,45 ± 0,482|0,19']):
 v=s.split('|')
 if not i:v[2]='Max |ΔT| (°C)';v[4]='Max |ΔRH| (%RH)'
 fill(t,i,v)
 for c in t.rows[i].cells:c.paragraphs[0].alignment=1
para(198,'Ở mỗi lượt, nhóm lấy số đo của từng cảm biến trừ đi trung bình của cả ba để tính ΔT và ΔRH. Độ lệch nhiệt độ lớn nhất là 0,14 °C, dưới ngưỡng đối chiếu nội bộ 0,5 °C. Nhóm giữ nguyên số đo, không bù lệch nhiệt độ.')
pic(198,['T1/data/T1_correlation_timeseries.png'],14,'Hình 5.2. Nhiệt độ và độ ẩm của ba đầu đo trong 100 lượt lấy mẫu.')
para(198,'Nhiệt độ của ba đầu đo biến thiên cùng chiều (hệ số Pearson r từ 0,9876 đến 0,9927). Chênh lệch nhiệt độ lớn nhất giữa hai đầu đo là 0,23 °C (S1 và S3). Với độ ẩm, S1 cao hơn S2 trung bình 1,27 điểm phần trăm RH, chênh lệch lớn nhất là 2,06 điểm phần trăm RH.')
para(198,'Độ lệch chuẩn trong bảng bao gồm cả biến động của môi trường trong thời gian đo. Để kiểm chứng độ chính xác tuyệt đối theo NFR-01a và NFR-01b, nhóm cần đo lại cùng nhiệt ẩm kế chuẩn trong điều kiện ổn định.')
P[198].paragraph_format.keep_with_next=True
para(217,'Nguyên mẫu nút cảm biến',True)
para(217,'Nhóm lắp ESP32-C6 trên bảng cắm thử và bố trí cụm pin phía sau. Đầu đo SHT30 nối ra ngoài bằng dây dẫn để có thể đặt cách xa bo mạch khi đo. Cả nút lá và nút chuyển tiếp đều dùng cấu hình cảm biến này.')
pic(217,['Prototype_face.jpg','Prototype_side.jpg'],8.3,'Hình 6.1. Mặt trước của nút cảm biến (trái) và góc nhìn bên cho thấy vị trí cụm pin (phải).')
u=deepcopy(T[25]._tbl);T[25]._tbl.addprevious(u);t=Table(u,T[25]._parent)
for i,s in enumerate(['Giá trị ghi nhận','T1 – Đối chiếu SHT30, 02/01/2027, 01:57:59–02:01:16','ESP32-C6, UART, tắt Wi-Fi. SDA/SCL của S1, S2, S3 lần lượt là GPIO 6/7, 4/5 và 2/3.','Ba đầu đo đặt sát nhau trên bàn (Hình 5.1).','Khoảng 2 s/lượt. Log không ghi nguồn cấp.','100/100 lượt hợp lệ, 300 cặp số đo trong 196 s theo đồng hồ ESP32-C6.','ΔTᵢ = Tᵢ − (T₁ + T₂ + T₃)/3. Max |ΔTᵢ| = 0,14 °C ≤ 0,5 °C. Chưa có thiết bị chuẩn độc lập.','T1/data/T1_correlation.csv và T1/T1_setup.jpg']):fill(t,i,[s],1)
fill(T[30],1,['3 SHT30, 100 lượt','Max |ΔT| = 0,14 °C so với trung bình','Đối chiếu nhiệt kế chuẩn','Đạt ngưỡng nội bộ. Thiếu chuẩn độc lập.','Bảng 5.1, Hình 5.1–5.2'],1)
fill(T[31],1,['Đối chiếu nhiệt độ với thiết bị chuẩn','100 lượt hợp lệ. Chênh lệch lớn nhất giữa hai đầu đo 0,23 °C.','Chưa đủ căn cứ kết luận độ chính xác tuyệt đối','Bảng 5.1. Cần đo thêm với nhiệt ẩm kế chuẩn.'],1)
d.save('Note/checkWSN.docx')

