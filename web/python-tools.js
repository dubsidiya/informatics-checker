/* Python analysis for the editor. All positions are UTF-16 offsets, as in CodeMirror. */
const PythonTools = (() => {
  const { parser } = typeof module === "object" ? require("./vendor/lezer-python/parser.min.js") : PythonGrammar;
  const modules = new Map(Object.entries({
    math: "ceil floor factorial gcd lcm isqrt sqrt pow log log2 log10 prod dist hypot sin cos tan radians degrees fabs inf pi e",
    itertools: "product permutations combinations combinations_with_replacement accumulate chain groupby repeat count cycle islice pairwise",
    functools: "lru_cache cache reduce partial",
    collections: "Counter defaultdict deque namedtuple",
    ipaddress: "ip_address ip_network ip_interface IPv4Address IPv4Network",
    string: "ascii_letters ascii_uppercase ascii_lowercase digits hexdigits punctuation whitespace",
    re: "findall finditer fullmatch match search sub split compile escape",
    random: "choice choices randint random randrange sample shuffle",
    sys: "stdin stdout setrecursionlimit getrecursionlimit",
    statistics: "mean median mode",
    bisect: "bisect bisect_left bisect_right insort",
    heapq: "heapify heappop heappush nlargest nsmallest",
  }));
  const methods = new Map(Object.entries({
    list: "append clear copy count extend index insert pop remove reverse sort",
    tuple: "count index",
    str: "capitalize casefold center count endswith find format index isalnum isalpha isdigit islower isnumeric isspace isupper join lower lstrip partition replace removeprefix removesuffix rfind rjust rsplit rstrip split splitlines startswith strip upper zfill",
    dict: "clear copy fromkeys get items keys pop popitem setdefault update values",
    set: "add clear copy difference discard intersection issubset issuperset pop remove symmetric_difference union update",
    file: "close read readline readlines seek tell",
    int: "bit_count bit_length",
    float: "is_integer",
  }));
  const allMethods = Array.from(new Set(Array.from(methods.values()).join(" ").split(" ")));
  const keywords = "False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield".split(" ");
  const builtins = "abs all any bin bool bytes chr dict divmod enumerate filter float format frozenset hex input int isinstance iter len list map max min next oct open ord pow print range repr reversed round set slice sorted str sum tuple type zip".split(" ");
  const signatures = new Map(Object.entries({
    print: "*values, sep=' ', end='\\n'", input: "prompt=''", range: "start, stop, step=1",
    open: "file, mode='r', encoding=None", int: "x, base=10", float: "x", str: "object",
    enumerate: "iterable, start=0", round: "number, ndigits=None", sorted: "iterable, key=None, reverse=False",
    map: "function, iterable, *iterables", filter: "function, iterable", zip: "*iterables",
    max: "iterable, key=None", min: "iterable, key=None", sum: "iterable, start=0",
    len: "obj", abs: "x", pow: "base, exp, mod=None", lru_cache: "maxsize=128, typed=False",
    product: "*iterables, repeat=1", permutations: "iterable, r=None", combinations: "iterable, r",
    combinations_with_replacement: "iterable, r", split: "sep=None, maxsplit=-1", replace: "old, new, count=-1",
    append: "x", extend: "iterable", insert: "index, value", join: "iterable", strip: "chars=None",
    count: "value", index: "value", sort: "key=None, reverse=False", add: "value", get: "key, default=None",
    read: "size=-1", readline: "size=-1", readlines: "hint=-1", ip_network: "address, strict=True",
    ip_address: "address", sqrt: "x", gcd: "*integers", log: "x, base", isqrt: "n",
    list: "iterable=()", set: "iterable=()", tuple: "iterable=()", dict: "**kwargs",
  }));
  const literalTypes = new Map(Object.entries({
    String: "str", FormatString: "str", ArrayExpression: "list", ArrayComprehensionExpression: "list",
    DictionaryExpression: "dict", DictionaryComprehensionExpression: "dict", TupleExpression: "tuple",
    SetExpression: "set", SetComprehensionExpression: "set",
  }));
  const returns = new Map(Object.entries({
    input: "str", read: "str", readline: "str", strip: "str", rstrip: "str", lstrip: "str", lower: "str", upper: "str",
    replace: "str", join: "str", split: "list", splitlines: "list", readlines: "list", sorted: "list", open: "file",
    Counter: "dict", defaultdict: "dict", len: "int", ord: "int", chr: "str", sum: "int",
  }));
  const wordRE = /[\p{L}\p{N}_]+$/u;
  function text(source, node) {
    return node ? source.slice(node.from, node.to) : "";
  }
  function infer(source, node, known) {
    if (!node) return "";
    if (literalTypes.has(node.name)) return literalTypes.get(node.name);
    if (node.name === "Number") return text(source, node).includes(".") ? "float" : "int";
    if (node.name === "VariableName") return known.get(text(source, node))?.type || "";
    if (node.name === "CallExpression") {
      const call = text(source, node.firstChild).match(wordRE)?.[0];
      return returns.get(call) || (methods.has(call) ? call : "");
    }
    return "";
  }

  function diagnostic(source, node) {
    const parent = node.parent;
    let at = node.from;
    if (parent.name === "Body") {
      if (!source.slice(at).trim()) at = parent.from;
      return { at, message: "После двоеточия нужен блок с отступом" };
    }
    if (/String/.test(parent.name)) return { at: parent.from, message: "Проверь закрывающую кавычку" };
    const char = source[at];
    if (char === "=" && /^(If|While)Statement$/.test(parent.name)) {
      return { at, message: "Для сравнения используй ==", fix: { insert: "==", length: 1 } };
    }
    if (/^(If|For|While|With|Try)Statement$|^(Function|Class)Definition$/.test(parent.name)
        && !parent.getChild("Body") && (!char || char === "\n") && node.prevSibling) {
      const end = node.prevSibling.to;
      return { at: end, message: "В конце строки ожидается двоеточие", fix: { insert: ":", length: 0 } };
    }
    if (char && ")]}".includes(char)) return { at, message: "Проверь закрывающую скобку" };
    const pair = { "(": ")", "[": "]", "{": "}" }[parent.firstChild?.name];
    if (pair && parent.lastChild?.type.isError) {
      return { at: parent.from, message: `Проверь парную скобку «${pair}»` };
    }
    if (node.prevSibling?.name === "AssignOp") return { at, message: "После знака = нужно выражение" };
    if (parent.name === "MemberExpression") return { at, message: "После точки нужно имя" };
    return { at, message: "Проверь синтаксис в этой строке" };
  }

  function analyze(source) {
    // Limit automatic work on unusually large pasted files. Running remains available.
    const tree = parser.parse(source.length > 80000 ? "" : source);
    const names = new Map();
    const errors = [];
    let lastError = -1;
    const add = (node, kind, type = "", signature) => {
      if (node?.name !== "VariableName") return;
      const name = text(source, node);
      names.set(name, { name, kind, type, at: node.from, signature });
    };
    tree.iterate({ enter(cursor) {
      const kind = cursor.name;
      if (cursor.type.isError) {
        if (errors.length < 40) {
          const error = diagnostic(source, cursor.node);
          if (!errors.length || (error.at > lastError && source.slice(lastError, error.at).includes("\n"))) {
            errors.push(error);
            lastError = error.at;
          }
        }
        return false;
      }
      if (kind === "AssignStatement") {
        const node = cursor.node;
        const op = node.getChild("AssignOp");
        const rhs = op?.nextSibling;
        const annotation = text(source, node.getChild("TypeDef")).match(/:\s*(\w+)/)?.[1];
        const type = annotation || infer(source, rhs, names);
        for (const name of node.getChildren("VariableName")) {
          if (op && name.from >= op.from) break;
          add(name, "переменная", node.firstChild.nextSibling?.name === "," ? "" : type);
        }
      } else if (kind === "ForStatement" || kind === "WithStatement") {
        for (let child = cursor.node.firstChild; child; child = child.nextSibling) {
          if (child.name === "in") break;
          if (kind === "ForStatement") add(child, "переменная");
          else if (child.name === "as") add(child.nextSibling, "переменная", infer(source, child.prevSibling, names));
        }
      } else if (kind === "FunctionDefinition" || kind === "ClassDefinition") {
        const node = cursor.node;
        const params = node.getChild("ParamList");
        const signature = params ? text(source, params).slice(1, -1).replace(/\s+/g, " ") : "";
        add(node.getChild("VariableName"), kind === "ClassDefinition" ? "класс" : "функция", "", signature);
        for (const param of params?.getChildren("VariableName") || []) {
          if (["(", ",", "*", "**"].includes(param.prevSibling?.name)) add(param, "аргумент");
        }
      } else if (kind === "ImportStatement") {
        const node = cursor.node;
        for (let part = node.getChild("import")?.nextSibling; part; part = part.nextSibling) {
          if (part.name !== "VariableName" || part.prevSibling?.name === "as") continue;
          const name = text(source, part);
          const alias = part.nextSibling?.name === "as" ? part.nextSibling.nextSibling : part;
          if (node.getChild("from")) add(alias, "импорт", "", signatures.get(name));
          else add(alias, "модуль", name);
        }
      }
    }});
    return { source, tree, names, errors };
  }

  function complete(analysis, offset, files = [], manual = false) {
    const { source, names, tree } = analysis;
    const left = source.slice(source.lastIndexOf("\n", offset - 1) + 1, offset);
    const file = left.match(/\bopen\(\s*(['"])([^'"]*)$/);
    const prefix = file ? file[2] : left.match(wordRE)?.[0] || "";
    const from = offset - prefix.length;
    const lower = prefix.toLowerCase();
    const items = new Map();
    function add(name, kind, type = "", signature) {
      if (!name || items.has(name) || !name.toLowerCase().startsWith(lower)) return;
      if (name === prefix && !manual && !file) return;
      items.set(name, { name, kind, type, signature: (kind === "функция" || kind === "метод" || kind === "импорт")
        ? signature ?? signatures.get(name) : signature });
    }
    let node = tree.resolveInner(offset, -1);
    if (node.name === "Comment") return null;
    if (file) {
      for (const filename of files) add(filename, "файл");
    } else if (node.name === "String" || node.name === "FormatString" || node.parent?.name === "String") {
      return null;
    } else if (source[from - 1] === ".") {
      node = tree.resolveInner(from - 1, 1);
      while (node && node.name !== "MemberExpression") node = node.parent;
      if (!node) return null;
      const type = infer(source, node.firstChild, names) || text(source, node.firstChild);
      if (modules.has(type)) {
        for (const name of modules.get(type).split(" ")) add(name, /^(inf|pi|e|stdin|stdout|ascii_\w+|digits|hexdigits|punctuation|whitespace)$/.test(name) ? "значение" : "функция", type);
      } else {
        for (const name of methods.get(type)?.split(" ") || allMethods) add(name, "метод", methods.has(type) ? type : "");
      }
    } else {
      if (!manual && (prefix.length < 2 || /^\d/.test(prefix) || keywords.includes(prefix) || builtins.includes(prefix))) return null;
      const module = left.match(/^\s*from\s+(\w+)\s+import\s+[\w,\s]*$/)?.[1];
      if (module) {
        for (const name of modules.get(module)?.split(" ") || []) add(name, "импорт", module);
      } else if (/^\s*(?:from|import)\s+[\w, ]*$/.test(left)) {
        for (const name of modules.keys()) add(name, "модуль");
      } else {
        if (/^\s*(?:async\s+)?(?:def|class)\s+\w*$/.test(left)) return null;
        for (const entry of names.values()) {
          if (entry.at !== from) add(entry.name, entry.kind, entry.type, entry.signature);
        }
        for (const name of builtins) add(name, "функция");
        for (const name of keywords) add(name, "слово");
      }
    }
    return { from, prefix, items: Array.from(items.values()).slice(0, 80) };
  }

  function callAt(analysis, offset) {
    const { source, tree, names } = analysis;
    for (let n = tree.resolveInner(offset, -1); n; n = n.parent) {
      if (n.name !== "ArgList" || n.lastChild?.name === ")" && offset >= n.to) continue;
      const name = text(source, n.prevSibling).match(wordRE)?.[0];
      let params = names.get(name)?.signature ?? signatures.get(name);
      if (!params) return null;
      let index = 0;
      for (let child = n.firstChild; child && child.from < offset; child = child.nextSibling) {
        if (child.name === ",") index++;
      }
      if (name === "range" && !index && !n.getChild(",")) params = "stop";
      return { name, params, index };
    }
    return null;
  }

  return { analyze, complete, callAt };
})();
if (typeof module === "object") module.exports = PythonTools;
