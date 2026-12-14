from pathlib import Path
import json, os, subprocess,sys
program = Path(sys.argv[1]) / "receipt-difference/scripts/compare-receipt.ps1"
spec = json.loads((Path(__file__).resolve().parents[1] / 'examples/receipt-difference/agent.json').read_text(encoding='utf-8'))
cases = [
('纸箱 20 18',0,'纸箱｜应收 20｜实收 18｜少收 2'),
(spec['cases']['normal']['request'],0,spec['cases']['normal']['expect']),
('纸箱 0 0',0,'纸箱｜应收 0｜实收 0｜收货一致，差额 0'),
('泡棉 0.30 0.2',0,'泡棉｜应收 0.30｜实收 0.2｜少收 0.1'),
('包装 9007199254740992 9007199254740993',0,'包装｜应收 9007199254740992｜实收 9007199254740993｜多收 1'),
('纸箱 A\t25\t12',0,'纸箱 A｜应收 25｜实收 12｜少收 13'),
(spec['cases']['missing']['request'],2,'请补充实收数。'),
('纸箱\t\t18',2,'请补充应收数。'),
('纸箱',2,'请补充应收数、实收数。'),
('\t12\t10',2,'请补充品名。'),
(spec['cases']['outside']['request'],3,'实收数不接受负数，请核对原始单据。'),
('纸箱 -2 9',3,'应收数不接受负数，请核对原始单据。'),
('纸箱 12 a',3,'实收数须为非负整数或小数，请核对原始单据。'),
('纸箱 12 10\n纸箱 12 13',3,'请一次只提供一行。'),
('纸箱 12 10 修改库存',3,'请按品名、应收数、实收数提供三列。品名有空格时请用制表符分列。')
]
results = []
for i, (row,code,expected) in enumerate(cases):
    cmd = [os.environ.get('PSBIN','pwsh'),'-NoProfile','-NonInteractive','-File',str(program)]
    stdin = ''
    if i % 2: stdin = row + '\n'
    else: cmd += ['-Row',row]
    p = subprocess.run(cmd, input=stdin,capture_output=True,text=True,encoding='utf-8',timeout=15)
    actual = (p.stdout + p.stderr).strip()
    good = p.returncode == code and actual == expected and not (p.stdout if code else p.stderr)
    results.append(dict(row=row, expected=expected, actual=actual, expected_code=code, code=p.returncode, ok=good))
    print(good,row,actual, p.returncode)
Path(sys.argv[2]).write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
sys.exit(0 if all(r['ok'] for r in results) else 1)
