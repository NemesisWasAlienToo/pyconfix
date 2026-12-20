# MIT License
# 
# Copyright 2025 Nemesis
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the “Software”), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
# The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
# THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

def tokenize(expression: str):
    """Splits an expression string into tokens."""
    i = 0
    n = len(expression)
    tokens = []
    while i < n:
        char = expression[i]
        if char.isspace():
            i += 1
            continue
        # Handle hexadecimal (0x) and binary (0b) prefixes
        if char == '0' and i + 1 < n and expression[i+1].lower() in ('x', 'b'):
            prefix = expression[i:i+2].lower()
            start = i
            i += 2
            # Parse hex digits
            if prefix == '0x':
                while i < n and (expression[i].isdigit() or expression[i].lower() in 'abcdef'):
                    i += 1
            # Parse binary digits
            elif prefix == '0b':
                while i < n and expression[i] in '01':
                    i += 1
            tokens.append(expression[start:i])
        # Numeric literal: digit or dot (with digit following)
        elif char.isdigit() or (char == '.' and i + 1 < n and expression[i+1].isdigit()):
            start = i
            dot_count = 0
            if char == '.':
                dot_count += 1
            i += 1
            while i < n and (expression[i].isdigit() or (expression[i] == '.' and dot_count == 0)):
                if expression[i] == '.':
                    dot_count += 1
                i += 1
            tokens.append(expression[start:i])
        elif char.isalpha() or char == '_':  # Identifier token
            start = i
            while i < n and (expression[i].isalnum() or expression[i] == '_'):
                i += 1
            tokens.append(expression[start:i])
        elif char == "'":
            start = i
            i += 1
            while i < n and expression[i] != "'":
                i += 1
            if i >= n:
                raise ValueError(f"Unterminated string literal: {expression[start:]}")
            i += 1  # include closing quote
            tokens.append(expression[start:i])
        elif expression[i:i+3] in ('@&&', '@||', ';&&', ';||'):
            tokens.append(expression[i:i+3])
            i += 3
        elif char in ('&', '|', '!', '=', '>', '<', '+', '-', '*', '/', '^', '%'):
            # Check for two-character operators
            if i + 1 < n and expression[i:i+2] in ('&&', '||', '==', '!=', '>=', '<=', '>>', '<<', '**'):
                tokens.append(expression[i:i+2])
                i += 2
            else:
                tokens.append(char)
                i += 1
        elif char in ('(', ')'):
            tokens.append(char)
            i += 1
        else:
            raise ValueError(f"Unexpected character: {char}")
    return tokens

def shunting_yard(tokens, precedence=None):
    """
    Converts a list of tokens (in infix notation) to a postfix list.
    Precedence mapping (high to low), with the bitwise family ordered as in C
    (<<,>> above &, above ^, above |) and kept above the comparison operators:
      !   : 10
      **  : 9 (power)
      u-  : 8.5 (unary minus; below ** as in Python, so -2**2 == -4)
      *, /, % : 8
      +, - : 7
      <<, >> : 6
      &   : 5
      ^   : 4
      |   : 3
      ==, !=, >, <, >=, <= : 2
      @&& : 1.8 (both sides at once)
      @|| : 1.7
      ;&& : 1.6 (both sides, in order)
      ;|| : 1.5
      &&  : 1
      ||  : 0
    A name directly followed by ``()`` is a call and becomes a ``()`` token right
    after that name. Calls take no arguments.
    """
    if precedence is None:
        precedence = {
            '!': 10,
            '**': 9,
            'u-': 8.5,
            '*': 8, '/': 8, '%': 8,
            '+': 7, '-': 7,
            '<<': 6, '>>': 6,
            '&': 5,
            '^': 4,
            '|': 3,
            '==': 2, '!=': 2, '>': 2, '<': 2, '>=': 2, '<=': 2,
            '@&&': 1.8, '@||': 1.7,
            ';&&': 1.6, ';||': 1.5,
            '&&': 1,
            '||': 0,
        }
    right_associative = {'!', '**'}
    # Prefix operators have no left operand, so pushing one never pops anything.
    prefix = {'!', 'u-'}
    output = []
    operators = []
    prev = None
    skip = False
    for i, token in enumerate(tokens):
        if skip:
            skip = False
            continue
        if token == '(' and prev is not None and prev.isidentifier():
            if tokens[i + 1:i + 2] != [')']:
                raise ValueError(f"Calls take no arguments: {prev}(...)")
            output.append('()')
            prev = ')'
            skip = True
            continue
        # A '-' is unary when nothing that could be a left operand precedes it.
        if token == '-' and (prev is None or prev == '(' or prev in precedence):
            token = 'u-'
        prev = token
        # Check if token is numeric, identifier, or a quoted string.
        if token.replace('.', '', 1).isdigit() or token.isalnum() or (token.startswith("'") and token.endswith("'")) or '_' in token:
            output.append(token)
        elif token in prefix:
            operators.append(token)
        elif token in precedence:
            if token in right_associative:
                while operators and operators[-1] != '(' and precedence[operators[-1]] > precedence[token]:
                    output.append(operators.pop())
            else:
                while operators and operators[-1] != '(' and precedence[operators[-1]] >= precedence[token]:
                    output.append(operators.pop())
            operators.append(token)
        elif token == '(':
            operators.append(token)
        elif token == ')':
            while operators and operators[-1] != '(':
                output.append(operators.pop())
            if operators and operators[-1] == '(':
                operators.pop()
            else:
                raise ValueError("Mismatched parentheses")
    while operators:
        op = operators.pop()
        if op in ('(', ')'):
            raise ValueError("Mismatched parentheses")
        output.append(op)
    return output

class BooleanExpressionParser:
    """
    Evaluates boolean and arithmetic expressions using tokenizing,
    postfix conversion, and evaluation routines.
    """
    def __init__(self, enumerator=None):
        self.enumerator = enumerator if enumerator is not None else {}

    def eval_operator(self, op, right, left=None):
        if op == '!':
            return not bool(right)
        elif op == 'u-':
            return -right if right is not None else None
        elif op not in ('&&', '||', '==', '!=') and (left is None or right is None):
            # A disabled option is None: anything computed from it is None too.
            return None
        elif op == '&&':
            return bool(left) and bool(right)
        elif op == '||':
            return bool(left) or bool(right)
        elif op == '==':
            return left == right
        elif op == '!=':
            return left != right
        elif op == '>':
            return left > right
        elif op == '<':
            return left < right
        elif op == '>=':
            return left >= right
        elif op == '<=':
            return left <= right
        elif op == '+':
            return left + right
        elif op == '-':
            return left - right
        elif op == '*':
            return left * right
        elif op == '/':
            return left / right
        elif op == '**':
            return left ** right
        elif op == '%':
            return left % right
        elif op == '&':
            return left & right
        elif op == '|':
            return left | right
        elif op == '^':
            return left ^ right
        elif op == '>>':
            return left >> right
        elif op == '<<':
            return left << right
        else:
            raise ValueError(f"Unknown operator: {op}")

    def _lazy_operation(self, op, get_right, get_left=None, run=None):
        """A function computing ``op``. && and || only run ``get_right`` if needed.

        ``@`` and ``;`` hand both sides to ``run``: at once, or in order.
        """
        if op[0] in '@;':
            def both():
                left, right = run([get_left, get_right], in_order=op[0] == ';')
                return self.eval_operator(op[1:], left=left, right=right)
            return both
        if op == '&&':
            return lambda: bool(get_left()) and bool(get_right())
        if op == '||':
            return lambda: bool(get_left()) or bool(get_right())
        if get_left is None:
            return lambda: self.eval_operator(op, get_right())
        return lambda: self.eval_operator(op, left=get_left(), right=get_right())

    def _lazy_call(self, name, lookup):
        def call():
            target = lookup()
            if not callable(target):
                raise ValueError(f"'{name}' cannot be called")
            return target()
        return call

    def _lazy_value(self, token, getter):
        """A function giving the value of ``token``."""
        if token == 'true':
            return lambda: True
        if token == 'false':
            return lambda: False
        if token.replace('.', '', 1).isdigit():
            value = float(token) if '.' in token else int(token)
            return lambda: value
        # @TODO Optimize this, this can be done during tokenization
        if token.lower().startswith('0x'):
            return lambda: int(token, 16)
        if token.lower().startswith('0b'):
            return lambda: int(token, 2)
        if token.startswith("'") and token.endswith("'"):
            return lambda: token[1:-1]
        return lambda: getter(token)

    def evaluate_postfix(self, tokens, getter, allow_calls=False, run=None):
        """
        Evaluates a postfix expression given:
        - tokens: list of tokens in postfix order,
        - getter: a function that returns the value for a given token,
        - allow_calls: whether ``NAME()`` is allowed; raises ValueError if not,
        - run: runs the sides of ``@`` and ``;``, like :meth:`TaskRunner.run`.

        Nothing runs until the whole expression is built, so a malformed one has
        no side effects and && and || can skip their right side.
        """
        lazy_values = []
        previous = None
        for token in tokens:
            if token == '()':
                if not allow_calls:
                    raise ValueError(f"Calls are not allowed in this context: {previous}()")
                lazy_values.append(self._lazy_call(previous, lazy_values.pop()))
            elif token in ('!', 'u-'):
                if not lazy_values:
                    raise ValueError(f"Missing operand for '{token}'")
                lazy_values.append(self._lazy_operation(token, lazy_values.pop()))
            elif token.replace('.', '', 1).isdigit() or token.isalnum() or '_' in token \
                    or (token.startswith("'") and token.endswith("'")):
                lazy_values.append(self._lazy_value(token, getter))
            else:
                if len(lazy_values) < 2:
                    raise ValueError(f"Missing operands for '{token}'")
                get_right = lazy_values.pop()
                get_left = lazy_values.pop()
                lazy_values.append(self._lazy_operation(token, get_right, get_left, run))
            previous = token
        if len(lazy_values) != 1:
            raise ValueError("Invalid expression: extra items remain on the stack")
        return lazy_values[0]()
