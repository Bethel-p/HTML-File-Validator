import sys


class HTMLValidationError(Exception):
    def __init__(self, msg, line_no):
        self.message = msg
        self.line = line_no
        super().__init__(msg)


class TagStack:
    def __init__(self):
        self.data = []

    def push(self, entry):
        self.data.append(entry)

    def pop(self):
        if self.is_empty():
            return None
        return self.data.pop()

    def peek(self):
        if self.is_empty():
            return None
        return self.data[-1]

    def is_empty(self):
        return len(self.data) == 0


class HtmlScanner:
    def __init__(self, raw_html):
        self.src = raw_html
        self.idx = 0
        self.cur_line = 1
        self.out = []

    def step_to(self, target_idx):
        self.cur_line += self.src[self.idx:target_idx].count("\n")
        self.idx = target_idx

    def scan(self):
        n = len(self.src)
        while self.idx < n:
            start_idx = self.idx
            tok_line = self.cur_line

            if self.src[start_idx] != "<":
                lt_pos = self.src.find("<", start_idx)
                if lt_pos == -1:
                    lt_pos = n
                self.out.append(("TEXT", self.src[start_idx:lt_pos], tok_line))
                self.step_to(lt_pos)
                continue

            if self.src.startswith("<!--", start_idx):
                close_pos = self.src.find("-->", start_idx + 4)
                if close_pos == -1:
                    raise HTMLValidationError("Unfinished comment", tok_line)
                self.out.append(("COMMENT", "", tok_line))
                self.step_to(close_pos + 3)
                continue

            if self.src.startswith("<!", start_idx):
                gt_pos = self.src.find(">", start_idx + 2)
                if gt_pos == -1:
                    raise HTMLValidationError("Unfinished declaration", tok_line)
                decl_text = self.src[start_idx + 2:gt_pos].strip()
                if not self._check_doctype(decl_text):
                    raise HTMLValidationError("Invalid DOCTYPE declaration", tok_line)
                self.out.append(("DOCTYPE", "html", tok_line))
                self.step_to(gt_pos + 1)
                continue

            tag_end = self._find_closing_bracket(start_idx + 1, tok_line)
            inside = self.src[start_idx + 1:tag_end].strip()
            if inside == "":
                raise HTMLValidationError("Empty tag", tok_line)

            if inside.startswith("/"):
                name = self._read_close_tag(inside, tok_line)
                self.out.append(("CLOSE", name, tok_line))
            else:
                name, void_slash = self._read_open_tag(inside, tok_line)
                self.out.append(("OPEN", (name, void_slash), tok_line))

            self.step_to(tag_end + 1)

        return self.out

    def _find_closing_bracket(self, pos, tok_line):
        active_quote = None
        total = len(self.src)
        while pos < total:
            ch = self.src[pos]
            if active_quote is not None:
                if ch == active_quote:
                    active_quote = None
            elif ch == '"' or ch == "'":
                active_quote = ch
            elif ch == ">":
                return pos
            pos += 1
        raise HTMLValidationError("Unfinished tag", tok_line)

    def _check_doctype(self, decl_text):
        tokens = decl_text.split()
        if len(tokens) != 2:
            return False
        return tokens[0].lower() == "doctype" and tokens[1].lower() == "html"

    def _read_identifier(self, buf, i):
        if i >= len(buf) or not buf[i].isalpha():
            return None, i
        start = i
        i += 1
        while i < len(buf) and (buf[i].isalnum() or buf[i] in ("-", "_", ":")):
            i += 1
        return buf[start:i].lower(), i

    def _read_close_tag(self, inside, tok_line):
        i = 1
        while i < len(inside) and inside[i].isspace():
            i += 1
        name, i = self._read_identifier(inside, i)
        if name is None:
            raise HTMLValidationError("Malformed closing tag", tok_line)
        while i < len(inside) and inside[i].isspace():
            i += 1
        if i != len(inside):
            raise HTMLValidationError("Malformed closing tag", tok_line)
        return name

    def _read_open_tag(self, inside, tok_line):
        name, i = self._read_identifier(inside, 0)
        if name is None:
            raise HTMLValidationError("Malformed opening tag", tok_line)

        has_slash = False
        tail = len(inside) - 1
        while tail >= i and inside[tail].isspace():
            tail -= 1
        if tail >= i and inside[tail] == "/":
            has_slash = True
            inside = inside[:tail]

        i = self._read_attrs(inside, i, tok_line)
        if i != len(inside):
            raise HTMLValidationError("Malformed opening tag", tok_line)
        return name, has_slash

    def _read_attrs(self, inside, i, tok_line):
        size = len(inside)
        while i < size:
            if not inside[i].isspace():
                raise HTMLValidationError("Malformed attribute", tok_line)
            while i < size and inside[i].isspace():
                i += 1
            if i >= size:
                break

            if not (inside[i].isalpha() or inside[i] in ("_", ":")):
                raise HTMLValidationError("Malformed attribute", tok_line)
            i += 1
            while i < size and (inside[i].isalnum() or inside[i] in ("-", "_", ":", ".")):
                i += 1

            while i < size and inside[i].isspace():
                i += 1
            if i >= size or inside[i] != "=":
                continue

            i += 1
            while i < size and inside[i].isspace():
                i += 1
            if i >= size:
                raise HTMLValidationError("Missing attribute value", tok_line)

            q = inside[i]
            if q not in ('"', "'"):
                raise HTMLValidationError("Attribute value must be quoted", tok_line)

            i += 1
            end_q = inside.find(q, i)
            if end_q == -1:
                raise HTMLValidationError("Unfinished attribute value", tok_line)
            i = end_q + 1

        return i


class DocumentChecker:
    VOID_TAGS = {"br", "hr", "img", "meta", "link", "input"}

    def __init__(self, token_list):
        self.token_list = token_list
        self.stack = TagStack()
        self.saw_doctype = False
        self.saw_html = False
        self.closed_html = False
        self.html_start_line = 1
        self.saw_head = False
        self.closed_head = False
        self.saw_body = False
        self.closed_body = False

    def run_checks(self):
        for kind, payload, line_no in self.token_list:
            if kind == "COMMENT":
                continue
            if kind == "DOCTYPE":
                if self.saw_doctype:
                    raise HTMLValidationError("Duplicate DOCTYPE declaration", line_no)
                if self.saw_html:
                    raise HTMLValidationError("DOCTYPE must come before <html>", line_no)
                self.saw_doctype = True
                continue

            if kind == "TEXT":
                self._check_text(payload, line_no)
            elif kind == "OPEN":
                tag_name, has_slash = payload
                self._check_open(tag_name, has_slash, line_no)
            elif kind == "CLOSE":
                self._check_close(payload, line_no)

        if not self.stack.is_empty():
            leftover_tag, open_line = self.stack.peek()
            raise HTMLValidationError(f"Unclosed <{leftover_tag}> tag", open_line)

        if not self.saw_doctype:
            raise HTMLValidationError("Missing DOCTYPE html declaration", 1)
        if not self.saw_html:
            raise HTMLValidationError("Missing <html> root element", 1)
        if not self.saw_head:
            raise HTMLValidationError("Missing <head> element", self.html_start_line)
        if not self.saw_body:
            raise HTMLValidationError("Missing <body> element", self.html_start_line)
        if not self.closed_html:
            raise HTMLValidationError("Unclosed <html> root element", self.html_start_line)

        return True

    def _check_text(self, content, line_no):
        if content.strip() == "":
            return
        if self.stack.is_empty():
            raise HTMLValidationError("Text is not allowed outside the HTML root", line_no)

        parent = self.stack.peek()[0]
        if parent == "html":
            raise HTMLValidationError("Text is not allowed directly inside <html>", line_no)
        if parent == "head":
            raise HTMLValidationError("Text is not allowed directly inside <head>", line_no)

    def _check_open(self, tag_name, has_slash, line_no):
        parent_entry = self.stack.peek()

        if not self.saw_html:
            if not self.saw_doctype:
                raise HTMLValidationError("Missing DOCTYPE html before <html>", line_no)
            if tag_name != "html":
                raise HTMLValidationError("Root element must be <html>", line_no)
            if has_slash:
                raise HTMLValidationError("<html> cannot be self-closing", line_no)
            self.saw_html = True
            self.html_start_line = line_no
            self.stack.push((tag_name, line_no))
            return

        if self.closed_html:
            raise HTMLValidationError("Content is not allowed after </html>", line_no)
        if tag_name == "html":
            raise HTMLValidationError("Duplicate <html> root element", line_no)

        if tag_name == "head":
            if parent_entry is None or parent_entry[0] != "html":
                raise HTMLValidationError("<head> must be a direct child of <html>", line_no)
            if self.saw_head:
                raise HTMLValidationError("Duplicate <head> element", line_no)
            if self.saw_body:
                raise HTMLValidationError("<head> must come before <body>", line_no)
            self.saw_head = True
        elif tag_name == "body":
            if parent_entry is None or parent_entry[0] != "html":
                raise HTMLValidationError("<body> must be a direct child of <html>", line_no)
            if not self.closed_head:
                raise HTMLValidationError("<body> must come after <head> is closed", line_no)
            if self.saw_body:
                raise HTMLValidationError("Duplicate <body> element", line_no)
            self.saw_body = True
        else:
            if parent_entry is None:
                raise HTMLValidationError("Tag found outside <html> root", line_no)
            if parent_entry[0] == "html":
                raise HTMLValidationError("Only <head> and <body> are allowed directly inside <html>", line_no)

        if tag_name in self.VOID_TAGS:
            return
        if has_slash:
            raise HTMLValidationError(f"Ordinary tag <{tag_name}> must have a closing tag", line_no)

        self.stack.push((tag_name, line_no))

    def _check_close(self, tag_name, line_no):
        if self.stack.is_empty():
            raise HTMLValidationError(f"Unexpected closing tag </{tag_name}>", line_no)

        top_name, _ = self.stack.peek()
        if top_name != tag_name:
            raise HTMLValidationError(f"Expected </{top_name}>, found </{tag_name}>", line_no)

        self.stack.pop()

        if tag_name == "head":
            self.closed_head = True
        elif tag_name == "body":
            self.closed_body = True
        elif tag_name == "html":
            if not self.closed_head or not self.closed_body:
                raise HTMLValidationError("<html> must contain both <head> and <body>", line_no)
            self.closed_html = True


def main():
    if len(sys.argv) != 2:
        print("Usage: python html_validator.py <file.html>")
        return

    target_file = sys.argv[1]
    if not target_file.lower().endswith(".html"):
        print("Error: Please provide a file ending with .html")
        return

    try:
        with open(target_file, "r", encoding="utf-8") as fh:
            html_content = fh.read()

        scanner = HtmlScanner(html_content)
        tokens = scanner.scan()

        checker = DocumentChecker(tokens)
        checker.run_checks()

        print("Valid HTML under the assignment rules.")

    except HTMLValidationError as err:
        print(f"Line {err.line}: {err.message}")
    except (OSError, UnicodeError) as err:
        print(f"File error: {err}")


if __name__ == "__main__":
    main()