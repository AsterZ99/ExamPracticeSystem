import openpyxl
import os

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "题目"
ws.append(["type", "content", "option_a", "option_b", "option_c", "option_d", "answer", "tags"])
ws.append(["single", "中国的首都是？", "北京", "上海", "广州", "深圳", "北京", "地理"])
ws.append(["single", "Python中定义函数的关键字是？", "function", "def", "define", "func", "def", "Python基础"])
ws.append(["multiple", "以下哪些是关系型数据库？", "MySQL", "Redis", "MongoDB", "PostgreSQL", "MySQL,PostgreSQL", "数据库"])
ws.append(["judge", "地球是太阳系最大的行星。", "正确", "错误", "", "", "错误", "天文"])
ws.append(["judge", "HTTP是无状态的协议", "正确", "错误", "", "", "正确", "网络基础"])
ws.append(["fill", "Python中获取列表长度的函数是______", "", "", "", "", "len", "Python基础"])
ws.append(["essay", "请简述RESTful API的设计原则", "", "", "", "", "资源导向、统一接口、无状态", "开发规范"])
out = os.path.join(os.path.dirname(__file__), "sample-questions.xlsx")
wb.save(out)
print(f"OK - {os.path.getsize(out)} bytes")
