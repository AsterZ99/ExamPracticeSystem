import openpyxl
import os

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "题目"
ws.append(["type", "content", "option_a", "option_b", "option_c", "option_d", "answer", "difficulty", "tags"])
ws.append(["single", "中国的首都是？", "北京", "上海", "广州", "深圳", "北京", "1", "地理"])
ws.append(["single", "Python中定义函数的关键字是？", "function", "def", "define", "func", "def", "1", "Python基础"])
ws.append(["multiple", "以下哪些是关系型数据库？", "MySQL", "Redis", "MongoDB", "PostgreSQL", "MySQL,PostgreSQL", "2", "数据库"])
ws.append(["judge", "地球是太阳系最大的行星。", "", "", "", "", "错", "1", "天文"])
ws.append(["fill", "Python中获取列表长度的函数是______", "", "", "", "", "len", "1", "Python基础"])
ws.append(["essay", "请简述RESTful API的设计原则", "", "", "", "", "资源导向、统一接口、无状态", "3", "开发规范"])
out = os.path.join(os.path.dirname(__file__), "sample-questions.xlsx")
wb.save(out)
print(f"OK - {os.path.getsize(out)} bytes")
