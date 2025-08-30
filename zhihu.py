import os
import sys
import time
import shutil
import argparse
from pathlib import Path
from urllib.parse import urlparse
import subprocess

from DrissionPage import ChromiumPage, ChromiumOptions

import asyncio
from pyppeteer import launch

HTML_SKELETON = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style media="print">
  @page {
    margin: 10mm;
  }
  body {
    margin: 0;
  }
</style>
</head>
<body></body>
</html>
"""

def smart_scroll_to_bottom(page, step=400, idle_sec=0.02):
    """逐步滚动到页面底部，触发懒加载和 KaTeX 渲染"""
    last_scroll = 0
    while True:
        # 向下滚动 step 像素
        page.run_js(f'window.scrollBy(0, {step});')
        time.sleep(idle_sec)

        # 取当前滚动高度和总高度
        cur_scroll = page.run_js('return window.scrollY;')
        doc_height = page.run_js('return document.body.scrollHeight;')
        win_height = page.run_js('return window.innerHeight;')

        # 如果已经接近底部（可视区域底端 >= 文档高度），结束
        #if cur_scroll + win_height >= doc_height:
        #    break

        # 如果长时间没有增加，说明滚到底了
        if cur_scroll == last_scroll:
            break
        last_scroll = cur_scroll

    # 最后确保在最底部
    page.run_js('window.scrollTo(0, document.body.scrollHeight);')
    time.sleep(1.0)  # 给 KaTeX 最后一些渲染时间

def collect_head_styles(page):
    """从目标页 head 中收集所有 <style> 的文本，按顺序拼接。"""
    js = """
    const arr = [];
    const styles = document.head ? document.head.querySelectorAll('style') : [];
    for (const st of styles) { arr.push(st.textContent || ''); }
    return arr;
    """
    try:
        styles = page.run_js(js) or []
    except Exception:
        styles = []
    return "\n\n".join(styles)


def get_outer_html_by_xpath(page, xpath):
    """安全获取某 XPath 节点的 outerHTML，不存在则返回空字符串。"""
    # DrissionPage 的选择器：前缀 'x:' 代表 XPath
    ele = page.ele(f'x:{xpath}')
    if ele is None:
        return ''
    # 尝试 ele.html（通常为 outerHTML）
    try:
        html = ele.html
        if html:
            return html
    except Exception:
        pass
    # 回退用 JS 拿 outerHTML
    js = """
    const xp = arguments[0];
    const res = document.evaluate(xp, document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
    return res ? res.outerHTML : '';
    """
    try:
        return page.run_js(js, xpath) or ''
    except Exception:
        return ''


def assemble_result_html(collected_styles, extra_css, section_htmls):
    """把骨架 + 样式 + 两个片段组装成最终 HTML。"""
    from bs4 import BeautifulSoup  # 仅用于拼 DOM，若未安装可改纯字符串法
    soup = BeautifulSoup(HTML_SKELETON, 'html.parser')

    head = soup.head
    # 复制 style
    if collected_styles.strip():
        st = soup.new_tag('style')
        st.string = collected_styles
        head.append(st)

    # 加上额外 CSS
    if extra_css.strip():
        st2 = soup.new_tag('style')
        st2.string = extra_css
        head.append(st2)

    body = soup.body
    for block in section_htmls:
        if block and block.strip():
            # 以占位容器包裹，避免孤儿根节点
            holder = soup.new_tag('div')
            holder['data-origin'] = 'extracted'
            holder.append(BeautifulSoup(block, 'html.parser'))
            body.append(holder)

    return str(soup)


def find_browser_exe():
    """尽量找到可用的浏览器（Chrome / Edge / Chromium）。"""
    candidates = [
        # Windows 常见安装路径
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        # PATH 中
        shutil.which("chrome"),
        shutil.which("chrome.exe"),
        shutil.which("chromium"),
        shutil.which("chromium.exe"),
        shutil.which("msedge"),
        shutil.which("msedge.exe"),
    ]
    for p in candidates:
        if p and os.path.exists(p):
            return p
    return None


async def html_to_pdf(html_path, pdf_path):
    browser = await launch(
        headless=True,
        executablePath=find_browser_exe(),   # 指定本机浏览器
        args=["--no-sandbox"]
    )
    page = await browser.newPage()
    await page.goto(f'file:///{os.path.abspath(html_path)}', {"waitUntil": "networkidle0"})
    await page.pdf({
        "path": pdf_path,
        "format": "A4",
        "printBackground": True,
        "displayHeaderFooter": False   # 关键: 不要页眉页脚
    })
    await browser.close()

def main():
    parser = argparse.ArgumentParser(description="将知乎专栏转换成干净的 HTML/PDF（默认不生成 PDF）")
    parser.add_argument("url", help="知乎专栏文章 URL 或 ID")
    parser.add_argument("-o", "--out", help="输出 HTML 文件路径（默认自动根据标题命名）", default=None)
    parser.add_argument("-p", "--pdf", help="生成 PDF（需要本机安装 Chrome/Edge）", action="store_true")
    parser.add_argument("-w", "--wait", type=float, default=0.02, help="滚动每步等待秒数（默认 0.8），若生成 HTML/PDF 的数学公式未正常渲染，可以调高此项值")
    #parser.add_argument("--hl", help="无头模式", action="store_true")
    args = parser.parse_args()

    co = ChromiumOptions().headless(False)  # 可见模式更稳定；如需无头可设 True # 无头无法正常运行
    '''
    if args.hl:
        co.set_argument('--disable-gpu')
        co.set_argument('--no-sandbox')
        co.set_argument('--disable-dev-shm-usage')
        co.set_argument('--disable-blink-features=AutomationControlled')  # 反检测
        co.set_user_agent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
    '''
    page = ChromiumPage(co)

    # 将文章 ID 转换为网址
    try:
        int(args.url)
        args.url = f'https://zhuanlan.zhihu.com/p/{args.url}'
    except:
        pass

    page.get(args.url)
    # 等首屏稳定
    time.sleep(1.2)

    # 关闭登录弹窗
    try:
        page.ele('x:/html/body/div[6]/div/div/div/div[2]/button').click()
    except:
        pass
    '''
    try:
        page.ele('x:/html/body/div[5]/div/div/div/div[2]/button').click()
    except:
        pass
    '''

    # 获取标题
    title = page.ele('x://*[@id="root"]/div/main/div/div[3]/div[1]/div/article/header/h1').text

    # 3) 滚到末尾触发 KaTeX/图片懒加载
    smart_scroll_to_bottom(page, idle_sec=args.wait)

    # 4) 收集 head 中全部 <style>
    collected_styles = collect_head_styles(page)

    # 6) 获取 /html/body/div[1]
    mathjax_block = get_outer_html_by_xpath(page, "/html/body/div[1]")

    # 7) 获取文章主要内容
    article_xpath = '//*[@id="root"]/div/main/div/div[3]/div[1]/div/article/div[1]'
    article_block = get_outer_html_by_xpath(page, article_xpath)

    # 5) 追加 CSS
    extra_css = """.RichText {
    background-color: white;
}"""

    # 1 & 8) 组装新页面并输出 HTML
    final_html = assemble_result_html(
        collected_styles=collected_styles,
        extra_css=extra_css,
        section_htmls=[mathjax_block, article_block]
    )

    # 输出路径
    out_html = args.out
    if not out_html:
        # 基于域名与时间生成文件名
        #netloc = urlparse(args.url).netloc.replace(':', '_')
        #out_html = f"zhihu_clean_{netloc}_{int(time.time())}.html"
        out_html = f'{title}.html'

    Path(out_html).write_text(final_html, encoding='utf-8')
    print(f"[OK] 已输出 HTML -> {out_html}")

    # 9) 可选转 PDF
    if args.pdf:
        out_pdf = os.path.splitext(out_html)[0] + ".pdf"
        asyncio.get_event_loop().run_until_complete(html_to_pdf(out_html, out_pdf))
        print(f"[OK] 已输出 PDF -> {out_pdf}")


if __name__ == "__main__":
    main()
