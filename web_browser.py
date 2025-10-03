import socket
import ssl
import tkinter as tk
import tkinter.font
from urllib.parse import urljoin

WIDTH, HEIGHT = 800, 600
HSTEP, VSTEP = 13, 18
SCROLL_STEP = 100

INHERITED_PROPERTIES = {
    "font-style": "normal",
    "font-weight": "normal",
    "font-size": "16px",
    "color": "black",
    "text-decoration": "none",
}

def get_font(size, weight, style, decoration):
    key = (size, weight, style, decoration)
    if key not in FONTS:

        slant = "italic" if style == "italic" else "roman"
        font = tk.font.Font(size=size, weight=weight, slant=slant, underline=(decoration == 'underline'))
        FONTS[key] = font
    return FONTS[key]

class Text:
    def __init__(self, text, parent):
        self.text = text
        self.children = []
        self.parent = parent

    def __repr__(self):
        return repr(self.text)

class Element:
    def __init__(self, tag, attributes, parent):
        self.tag = tag
        self.attributes = attributes
        self.children = []
        self.parent = parent

    def __repr__(self):
        return "<" + self.tag + ">"

class HTMLParser:
    SELF_CLOSING_TAGS = [
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    ]
    HEAD_TAGS = [
        "base", "basefont", "bgsound", "noscript",
        "link", "meta", "title", "style", "script",
    ]

    def __init__(self, body):
        self.body = body
        self.unfinished = []

    def parse(self):
        text = ""
        in_tag = False
        for c in self.body:
            if c == "<":
                in_tag = True
                if text: self.add_text(text)
                text = ""
            elif c == ">":
                in_tag = False
                self.add_tag(text)
                text = ""
            else:
                text += c
        if not in_tag and text:
            self.add_text(text)
        return self.finish()

    def get_attributes(self, text):
        parts = text.split()
        tag = parts[0].casefold()
        attributes = {}
        for attrpair in parts[1:]:
            if "=" in attrpair:
                key, value = attrpair.split("=", 1)
                if len(value) > 2 and value[0] in ["'", "\""]:
                    value = value[1:-1]
                attributes[key.casefold()] = value
            else:
                attributes[attrpair.casefold()] = ""
        return tag, attributes

    def add_text(self, text):
        if text.isspace(): return
        self.implicit_tags(None)
        parent = self.unfinished[-1]
        node = Text(text, parent)
        parent.children.append(node)

    def add_tag(self, tag):
        tag, attributes = self.get_attributes(tag)
        if tag.startswith("!"): return
        self.implicit_tags(tag)
        if tag.startswith("/"):
            if len(self.unfinished) == 1: return
            node = self.unfinished.pop()
            parent = self.unfinished[-1]
            parent.children.append(node)
        elif tag in self.SELF_CLOSING_TAGS:
            parent = self.unfinished[-1]
            node = Element(tag, attributes, parent)
            parent.children.append(node)
        else:
            parent = self.unfinished[-1] if self.unfinished else None
            node = Element(tag, attributes, parent)
            self.unfinished.append(node)

    def implicit_tags(self, tag):
        while True:
            open_tags = [node.tag for node in self.unfinished]
            if open_tags == [] and tag != "html":
                self.add_tag("html")
            elif open_tags == ["html"] and tag not in ["head", "body", "/html"]:
                if tag in self.HEAD_TAGS:
                    self.add_tag("head")
                else:
                    self.add_tag("body")
            elif open_tags == ["html", "head"] and tag not in ["/head"] + self.HEAD_TAGS:
                self.add_tag("/head")
            else:
                break

    def finish(self):
        if not self.unfinished:
            self.implicit_tags(None)
        while len(self.unfinished) > 1:
            node = self.unfinished.pop()
            parent = self.unfinished[-1]
            parent.children.append(node)
        return self.unfinished.pop()

class CSSParser:
    def __init__(self, s):
        self.s = s
        self.i = 0

    def whitespace(self):
        while self.i < len(self.s) and self.s[self.i].isspace():
            self.i += 1

    def literal(self, literal):
        assert self.i < len(self.s) and self.s[self.i] == literal
        self.i += 1

    def word(self):
        start = self.i
        while self.i < len(self.s):
            if self.s[self.i].isalnum() or self.s[self.i] in "#-.%":
                self.i += 1
            else:
                break
        assert self.i > start
        return self.s[start:self.i]

    def pair(self):
        prop = self.word()
        self.whitespace()
        self.literal(":")
        self.whitespace()
        val = self.word()
        return prop.lower(), val

    def body(self):
        pairs = {}
        self.whitespace()
        self.literal("{")
        self.whitespace()
        while self.i < len(self.s) and self.s[self.i] != "}":
            try:
                prop, val = self.pair()
                pairs[prop] = val
                self.whitespace()
                self.literal(";")
                self.whitespace()
            except AssertionError:
                why = self.s[self.i:]
                raise Exception("CSS Parser error " + why)
        self.literal("}")
        return pairs

    def selector(self):
        out = TagSelector(self.word().lower())
        self.whitespace()
        while self.i < len(self.s) and self.s[self.i] != "{":
            out = DescendantSelector(out, TagSelector(self.word().lower()))
            self.whitespace()
        return out

    def parse(self):
        rules = []
        self.whitespace()
        while self.i < len(self.s):
            try:
                selector = self.selector()
                body = self.body()
                rules.append((selector, body))
                self.whitespace()
            except Exception:
                why = self.s[self.i:]
                raise Exception("CSS Parser error " + why)
        return rules
    
    def parse_inline_style(self):
        pairs = {}
        self.whitespace()
        while self.i < len(self.s):
            try:
                prop, val = self.pair()
                pairs[prop] = val
                self.whitespace()
                if self.i < len(self.s) and self.s[self.i] == ';':
                    self.literal(";")
                self.whitespace()
            except (AssertionError, IndexError):
                break
        return pairs

class TagSelector:
    def __init__(self, tag):
        self.tag = tag
        self.priority = 1

    def matches(self, node):
        return isinstance(node, Element) and self.tag == node.tag

class DescendantSelector:
    def __init__(self, ancestor, descendant):
        self.ancestor = ancestor
        self.descendant = descendant
        self.priority = ancestor.priority + descendant.priority

    def matches(self, node):
        if not self.descendant.matches(node): return False
        while node.parent:
            if self.ancestor.matches(node.parent): return True
            node = node.parent
        return False

FONTS = {}

DEFAULT_STYLE_SHEET_CSS = """
body {
    font-size: 16px;
    font-weight: normal;
    font-style: normal;
}
h1 {
    font-size: 32px;
    font-weight: bold;
}
i {
    font-style: italic;
}
b {
    font-weight: bold;
}
a {
    color: blue;
    text-decoration: underline;
}
"""
DEFAULT_STYLE_SHEET = CSSParser(DEFAULT_STYLE_SHEET_CSS).parse()


def style(node, rules):
    node.style = {}
    for property, default_value in INHERITED_PROPERTIES.items():
        if node.parent:
            node.style[property] = node.parent.style[property]
        else:
            node.style[property] = default_value
            
    for selector, body in rules:
        if selector.matches(node):
            for property, value in body.items():
                node.style[property] = value

    if isinstance(node, Element) and "style" in node.attributes:
        pairs = CSSParser(node.attributes["style"]).parse_inline_style() 
        for property, value in pairs.items():
            node.style[property] = value

    if "font-size" in node.style:
        try:
            font_size = node.style["font-size"]
            if str(font_size).endswith("px"):
                node.style["font-size"] = int(font_size[:-2])
            elif str(font_size).endswith("%"):
                parent_font_size = node.parent.style["font-size"]
                node.style["font-size"] = int(parent_font_size * (float(font_size[:-1]) / 100.0))
        except (ValueError, TypeError):
            pass

    for child in node.children:
        style(child, rules)

def cascade_priority(rule):
    selector, body = rule
    return selector.priority

class URL:
    def __init__(self, url_str=""):
        if not url_str:
            self.scheme = "default"
            self.url = ""
            return
            
        self.url = url_str
        self.scheme, url = url_str.split("://", 1)
        assert self.scheme in ["http", "https", "file", "default"]
        
        if self.scheme == "file":
            self.path = url
            return

        if "/" not in url:
            url += "/"
        self.host, self.path = url.split("/", 1)
        self.path = "/" + self.path
        self.port = 80 if self.scheme == "http" else 443
    
    def resolve(self, rel_url):
        return URL(urljoin(self.url, rel_url))

    def request(self):
        if self.scheme == "default":
            return "<html><body><h1>Welcome!</h1><p>This is a default page. Click <a href='http://example.com'>here</a>.</p></body></html>"


        s = socket.socket(family=socket.AF_INET, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        s.connect((self.host, self.port))
        if self.scheme == "https":
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            s = ctx.wrap_socket(s, server_hostname=self.host)
        s.send(f"GET {self.path} HTTP/1.0\r\nHost: {self.host}\r\n\r\n".encode("utf8"))
        response = s.makefile("r", encoding="utf8", newline="\r\n")
        statusline = response.readline()
        version, status, explanation = statusline.split(" ", 2)
        headers = {}
        while True:
            line = response.readline()
            if line == "\r\n": break
            header, value = line.split(":", 1)
            headers[header.lower()] = value.strip()
        body = response.read()
        s.close()
        return body
    
    def __repr__(self):
        return f"URL('{self.url}')"

class BlockLayout:
    def __init__(self, node, parent, previous):
        self.node = node
        self.parent = parent
        self.previous = previous
        self.children = []
        self.x = self.y = self.width = self.height = 0
        self.display_list = []

    def layout(self):
        self.width = self.parent.width
        self.x = self.parent.x

        if self.previous:
            self.y = self.previous.y + self.previous.height
        else:
            self.y = self.parent.y
        
        self.cursor_x = 0
        self.cursor_y = 0
        self.line = []

        self.recurse(self.node)
        self.flush()

        for child in self.children:
            child.layout()

        self.height = self.cursor_y
    
    def recurse(self, node):
        if isinstance(node, Text):
            for word in node.text.split():
                self.word(node, word)
        elif isinstance(node, Element):
            block_tags = ["p", "div", "h1", "h2", "h3", "h4", "h5", "h6",
                          "ul", "ol", "li", "section", "article"]
            if node.tag in block_tags:
                self.flush()

            if node.tag == "br":
                self.flush()

            for child in node.children:
                self.recurse(child)

            if node.tag in block_tags:
                self.flush()

    def word(self, node, word):
        font = get_font(node.style["font-size"], node.style["font-weight"], node.style["font-style"], node.style["text-decoration"])
        w = font.measure(word)
        if self.cursor_x + w > self.width:
            self.flush()
        self.line.append((self.cursor_x, word, font, node))
        self.cursor_x += w + font.measure(" ")

    def flush(self):
        if not self.line: 
            return
        
        line = LineLayout(self.node, self, self.children[-1] if self.children else None)
        self.children.append(line)

        metrics = [font.metrics() for x, word, font, node in self.line]
        max_ascent = max([metric["ascent"] for metric in metrics])
        baseline = self.cursor_y + 1.2 * max_ascent

        line_width = self.line[-1][0] + self.line[-1][2].measure(self.line[-1][1])

        first_node = self.line[0][3]

        ancestor = first_node
        while ancestor.parent and isinstance(ancestor.parent, Element):
            if ancestor.parent.tag in ["p", "div", "h1", "h2", "h3", "h4", "h5", "h6",
                                       "ul", "ol", "li", "section", "article"]:
                ancestor = ancestor.parent
                break
            ancestor = ancestor.parent

        align = getattr(ancestor, "style", {}).get("text-align", "left")

        if align == "center":
            shift_x = (self.width - line_width) // 2
        elif align == "right":
            shift_x = self.width - line_width
        else:
            shift_x = 0

        for x, word, font, node in self.line:
            text = TextLayout(node, word, line, line.children[-1] if line.children else None)
            text.x = x + shift_x
            text.y = baseline - font.metrics("ascent")
            text.font = font
            line.children.append(text)

        self.cursor_x = 0
        self.line = []
        max_descent = max([metric["descent"] for metric in metrics])
        self.cursor_y = baseline + 1.2 * max_descent

    def paint(self, display_list):
        bgcolor = self.node.style.get("background-color", "transparent")
        if bgcolor != "transparent":
            x2, y2 = self.x + self.width, self.y + self.height
            rect = DrawRect(self.x, self.y, x2, y2, bgcolor)
            display_list.append(rect)
            
        for child in self.children:
            child.paint(display_list)

    def click(self, x, y):
        if self.x <= x < self.x + self.width and \
           self.y <= y < self.y + self.height:
            for child in self.children:
                result = child.click(x, y)
                if result: return result
        return None

class LineLayout:
    def __init__(self, node, parent, previous):
        self.node = node
        self.parent = parent
        self.previous = previous
        self.children = []
        self.x = self.y = self.width = self.height = 0

    def layout(self):
        self.width = self.parent.width
        self.x = self.parent.x
        if self.previous:
            self.y = self.previous.y + self.previous.height
        else:
            self.y = self.parent.y

        for child in self.children:
            child.layout()

        if not self.children:
            self.height = 0
            return
        self.height = max([child.y + child.height - self.y for child in self.children])

    def paint(self, display_list):
        for child in self.children:
            child.paint(display_list)
            
    def click(self, x, y):
        if self.x <= x < self.x + self.width and \
           self.y <= y < self.y + self.height:
            for child in self.children:
                result = child.click(x, y)
                if result: return result
        return None

class TextLayout:
    def __init__(self, node, word, parent, previous):
        self.node = node
        self.word = word
        self.parent = parent
        self.previous = previous
        self.font = None
        self.x = self.y = self.width = self.height = 0

    def layout(self):
        self.width = self.font.measure(self.word)
        self.height = self.font.metrics("linespace")
        
    def paint(self, display_list):
        color = self.node.style["color"]
        display_list.append(DrawText(self.parent.x + self.x, self.parent.y + self.y, self.word, self.font, color))

    def click(self, x, y):
        if self.parent.x + self.x <= x < self.parent.x + self.x + self.width and \
           self.parent.y + self.y <= y < self.parent.y + self.y + self.height:
            return self.node
        return None

class DocumentLayout:
    def __init__(self, node, rules):
        self.node = node
        self.parent = None
        self.previous = None
        self.children = [BlockLayout(node, self, None)]
        self.rules = rules
        self.width = WIDTH - 2*HSTEP
        self.x = HSTEP
        self.y = VSTEP

    def layout(self):
        child = self.children[0]
        child.layout()
        self.height = child.height

    def paint(self):
        display_list = []
        self.children[0].paint(display_list)
        return display_list
    
    def click(self, x, y):
        return self.children[0].click(x, y)

class DrawText:
    def __init__(self, x1, y1, text, font, color):
        self.x1, self.y1, self.text, self.font, self.color = x1, y1, text, font, color
        self.y2 = y1 + font.metrics("linespace")

    def draw(self, scroll, canvas):
        canvas.create_text(
            self.x1, self.y1 - scroll,
            text=self.text,
            font=self.font,
            anchor="nw",
            fill=self.color,
        )
        
class DrawRect:
    def __init__(self, x1, y1, x2, y2, color):
        self.x1, self.y1, self.x2, self.y2, self.color = x1, y1, x2, y2, color
        
    def draw(self, scroll, canvas):
        font = get_font(16, "normal", "roman", "none")
        self.y2 = self.y1 + font.metrics("linespace") 

        canvas.create_rectangle(
            self.x1, self.y1 - scroll,
            self.x2, self.y2 - scroll,
            width=0,
            fill=self.color,
        )

class Browser:
    def __init__(self):
        self.window = tk.Tk()
        self.window.title("Moose Browser")
        self.history = []
        
        self.main_frame = tk.Frame(self.window)
        
        self.address_bar = tk.Entry(self.main_frame)
        self.address_bar.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.address_bar.bind("<Return>", self.address_bar_enter)

        self.back_button = tk.Button(self.main_frame, text="Back", command=self.back)
        self.back_button.pack(side=tk.LEFT)
        
        self.main_frame.pack(fill=tk.X)

        self.canvas = tk.Canvas(self.window, width=WIDTH, height=HEIGHT, bg="white")
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<Button-1>", self.handle_click)

        self.scroll = 0
        self.window.bind("<Down>", self.scrolldown)
        self.window.bind("<Up>", self.scrollup)

        self.window.bind("<Configure>", self.on_resize)

        self.default_style_sheet = DEFAULT_STYLE_SHEET

    def on_resize(self, e):
        if not hasattr(self, "nodes"):
            return

        self.document = DocumentLayout(self.nodes, self.rules)
        self.document.width = e.width - 2 * HSTEP
        self.document.layout()

        canvas_height = self.canvas.winfo_height()
        if self.scroll + canvas_height > self.document.height:
            self.scroll = max(0, self.document.height - canvas_height)

        self.display_list = self.document.paint()
        self.draw()

    def address_bar_enter(self, e):
        url = URL(self.address_bar.get())
        self.load(url)

    def back(self):
        if len(self.history) > 1:
            self.history.pop()
            self.load(self.history.pop(), from_history=True)
            
    def handle_click(self, e):
        x, y = e.x, e.y + self.scroll
        obj = self.document.click(x, y)
        if obj:
            while obj and not isinstance(obj, Element):
                obj = obj.parent
            if obj and obj.tag == "a" and "href" in obj.attributes:
                url = self.history[-1].resolve(obj.attributes["href"])
                self.load(url)

    def load(self, url, from_history=False):
        if not from_history:
            self.history.append(url)
        self.address_bar.delete(0, tk.END)
        self.address_bar.insert(0, url.url)
        
        body = url.request()
        self.nodes = HTMLParser(body).parse()

        self.rules = self.default_style_sheet.copy()
        links = [node.attributes["href"]
                 for node in self.nodes.children[0].children
                 if isinstance(node, Element) and node.tag == "link"
                 and "href" in node.attributes
                 and node.attributes.get("rel") == "stylesheet"]
        for link in links:
            try:
                body = url.resolve(link).request()
                self.rules.extend(CSSParser(body).parse())
            except:
                continue
        self.rules.sort(key=cascade_priority)
        
        style(self.nodes, self.rules)

        self.document = DocumentLayout(self.nodes, self.rules)
        self.document.layout()
        self.display_list = self.document.paint()
        self.draw()

    def draw(self):
        self.canvas.delete("all")
        canvas_height = self.canvas.winfo_height()
        for cmd in self.display_list:
            if not hasattr(cmd, 'y2'):
                cmd.y2 = cmd.y1 + 16 

            if cmd.y1 > self.scroll + canvas_height: continue
            if cmd.y2 < self.scroll: continue
            cmd.draw(self.scroll, self.canvas)
            
    def scrolldown(self, e):
        self.scroll += SCROLL_STEP
        self.draw()
        
    def scrollup(self, e):
        self.scroll -= SCROLL_STEP
        if self.scroll < 0: self.scroll = 0
        self.draw()

if __name__ == "__main__":
    import sys
    url_arg = sys.argv[1] if len(sys.argv) > 1 else ""
    browser = Browser()
    browser.load(URL(url_arg))
    tk.mainloop()