# zhihu-column-extractor

将知乎专栏转换成干净的 HTML/PDF

```
usage: zhihu.py [-h] [-o OUT] [-p] [-w WAIT] url

将知乎专栏转换成干净的 HTML/PDF（默认不生成 PDF）

positional arguments:
  url                   知乎专栏文章 URL 或 ID

options:
  -h, --help            show this help message and exit
  -o OUT, --out OUT     输出 HTML 文件路径（默认自动根据标题命名）
  -p, --pdf             生成 PDF（需要本机安装 Chrome/Edge）
  -w WAIT, --wait WAIT  滚动每步等待秒数（默认 0.8），若生成 HTML/PDF 的数学公式未正常渲染，可以调高此项值
```