/* Python analysis for the editor. All positions are UTF-16 offsets, as in CodeMirror. */
const PythonTools = (() => {
  const { parser } = typeof module === "object" ? require("./vendor/lezer-python/parser.min.js") : PythonGrammar;
  const modules = new Map(Object.entries({
    math: "ceil floor factorial comb gcd lcm isqrt sqrt pow log log2 log10 prod dist hypot sin cos tan radians degrees fabs inf pi e",
    itertools: "product permutations combinations combinations_with_replacement accumulate chain groupby repeat count cycle islice pairwise",
    functools: "lru_cache cache reduce partial",
    collections: "Counter defaultdict deque namedtuple",
    array: "array",
    fnmatch: "fnmatch fnmatchcase",
    ipaddress: "ip_address ip_network ip_interface IPv4Address IPv4Network IPv4Interface IPv6Address IPv6Network IPv6Interface",
    string: "ascii_letters ascii_uppercase ascii_lowercase digits hexdigits punctuation whitespace",
    re: "findall finditer fullmatch match search sub split compile escape",
    csv: "reader writer DictReader DictWriter",
    datetime: "date datetime time timedelta timezone",
    random: "choice choices randint random randrange sample shuffle",
    sys: "stdin stdout setrecursionlimit getrecursionlimit",
    statistics: "mean median mode",
    bisect: "bisect bisect_left bisect_right insort",
    heapq: "heapify heappop heappush nlargest nsmallest",
  }).map(([module, names]) => [module, new Set(names.split(" "))]));
  const moduleValues = new Set("inf pi e stdin stdout ascii_letters ascii_lowercase ascii_uppercase digits hexdigits punctuation whitespace".split(" "));
  function memberKind(module, name) {
    if (!modules.get(module)?.has(name)) return "импорт";
    if (moduleValues.has(name)) return "значение";
    if (module === "functools" && name === "cache") return "декоратор";
    return "функция";
  }
  const methods = new Map(Object.entries({
    list: "append clear copy count extend index insert pop remove reverse sort",
    tuple: "count index",
    bytes: "hex count find index startswith endswith split join replace strip",
    str: "capitalize casefold center count endswith find format index isalnum isalpha isdigit islower isnumeric isspace isupper join lower lstrip partition replace removeprefix removesuffix rfind rjust rsplit rstrip split splitlines startswith strip upper zfill",
    dict: "clear copy fromkeys get items keys pop popitem setdefault update values",
    set: "add clear copy difference discard intersection issubset issuperset pop remove symmetric_difference union update",
    file: "close read readline readlines seek tell",
    int: "bit_count bit_length",
    float: "is_integer",
    match: "group groups groupdict start end span",
    date: "weekday isoweekday isoformat strftime replace toordinal",
    timedelta: "total_seconds",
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
    ceil: "x", floor: "x", log2: "x", log10: "x", factorial: "n", dist: "p, q",
    hypot: "*coordinates", prod: "iterable, start=1", fnmatch: "name, pat", fnmatchcase: "name, pat",
    Counter: "iterable=None, **kwds", setrecursionlimit: "limit", bisect_left: "a, x, lo=0, hi=None, key=None",
    combinations_with_replacement: "iterable, r", split: "sep=None, maxsplit=-1", replace: "old, new, count=-1",
    append: "x", extend: "iterable", insert: "index, value", join: "iterable", strip: "chars=None",
    count: "value", index: "value", sort: "key=None, reverse=False", add: "value", get: "key, default=None",
    read: "size=-1", readline: "size=-1", readlines: "hint=-1", ip_network: "address, strict=True",
    reader: "csvfile, dialect='excel', **fmtparams", date: "year, month, day",
    timedelta: "days=0, seconds=0, microseconds=0, milliseconds=0, minutes=0, hours=0, weeks=0",
    finditer: "pattern, string, flags=0", group: "*groups",
    ip_address: "address", sqrt: "x", gcd: "*integers", log: "x, base", isqrt: "n",
    ip_interface: "address", comb: "n, k", bin: "number", format: "value, format_spec=''",
    hosts: "", subnets: "prefixlen_diff=1, new_prefix=None", supernet: "prefixlen_diff=1, new_prefix=None",
    overlaps: "other", subnet_of: "other", supernet_of: "other", address_exclude: "other", compare_networks: "other",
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
    bin: "str", format: "str", hex: "str", oct: "str", zfill: "str", bit_count: "int", bit_length: "int",
    ip_network: "network", ip_address: "address", ip_interface: "interface",
    finditer: "iterator:match", match: "match", fullmatch: "match", search: "match", group: "str",
    date: "date", datetime: "date", timedelta: "timedelta",
  }));
  for (const version of ["IPv4", "IPv6"]) {
    for (const kind of ["Network", "Address", "Interface"]) {
      returns.set(version + kind, kind.toLowerCase());
      signatures.set(version + kind, signatures.get("ip_" + kind.toLowerCase()));
    }
  }
  // Properties are values, not calls. Their types also drive chained suggestions.
  const commonIP = {
    compressed: "str", exploded: "str", version: "int", max_prefixlen: "int",
    is_global: "bool", is_private: "bool", is_link_local: "bool", is_loopback: "bool",
    is_multicast: "bool", is_reserved: "bool", is_unspecified: "bool",
  };
  const maskFields = {
    netmask: "address", hostmask: "address", with_netmask: "str", with_hostmask: "str", with_prefixlen: "str",
  };
  const fieldsByType = new Map([
    ["date", { year: "int", month: "int", day: "int" }],
    ["timedelta", { days: "int", seconds: "int", microseconds: "int" }],
    ["match", { string: "str", pos: "int", endpos: "int" }],
    ["network", { network_address: "address", broadcast_address: "address", num_addresses: "int",
      prefixlen: "int", ...maskFields, ...commonIP }],
    ["address", { packed: "bytes", reverse_pointer: "str", ...commonIP }],
    ["interface", { ip: "address", network: "network", packed: "bytes", reverse_pointer: "str", ...maskFields, ...commonIP }],
  ]);
  const networkMethods = new Map(Object.entries({
    hosts: "iterator:address", subnets: "iterator:network", supernet: "network", address_exclude: "iterator:network",
    overlaps: "bool", subnet_of: "bool", supernet_of: "bool", compare_networks: "int",
  }));
  const elementTypes = new Map([["network", "address"], ["bytes", "int"]]);
  const collections = new Map(Object.entries({
    list: "list", sorted: "list", tuple: "tuple", set: "set", iter: "iterator", reversed: "iterator", filter: "iterator",
  }));
  const comprehensions = new Map(Object.entries({
    ArrayComprehensionExpression: "list", SetComprehensionExpression: "set", ComprehensionExpression: "iterator",
  }));
  const wordRE = /[\p{L}\p{N}_]+$/u;
  function text(source, node) {
    return node ? source.slice(node.from, node.to) : "";
  }
  function callName(source, node, known) {
    const name = text(source, node).match(wordRE)?.[0];
    if (node?.name !== "VariableName") return name;
    const binding = known.get(name);
    return binding?.imported || (binding ? "" : name);
  }
  function annotationType(source, node, known) {
    if (node?.name !== "TypeDef") return "";
    const hint = text(source, node).replace(/^(?::|->)\s*/, "").replace(/^['"]/, "");
    const name = hint.match(/^(?:\w+\.)*(\w+)/)?.[1];
    if (!name) return "";
    const type = known.get(name)?.imported || name;
    const item = hint.match(/^(?:list|set|tuple)\[\s*(?:\w+\.)*(\w+)\s*(?:,\s*\.\.\.\s*)?\]/)?.[1];
    if (item) return collectionType(type, returns.get(known.get(item)?.imported || item) || item);
    return returns.get(type) || type;
  }
  function infer(source, node, known, depth = 0) {
    if (!node || depth > 20) return "";
    const nested = child => infer(source, child, known, depth + 1);
    // Infer the expression before "for" with temporary bindings. An expression
    // like [int(ip) for ip in net] contains integers, not addresses.
    const container = node.name === "ArgList" ? "iterator" : comprehensions.get(node.name);
    if (container && node.getChild("for")) {
      const local = new Map();
      const scope = { get: name => local.get(name) || known.get(name) };
      for (const loop of node.getChildren("for")) {
        for (const { variable, type } of loopBindings(source, loop, scope, depth + 1)) {
          local.set(text(source, variable), { type });
        }
      }
      const item = infer(source, node.firstChild.nextSibling, scope, depth + 1);
      return collectionType(container, item);
    }
    if (literalTypes.has(node.name)) return literalTypes.get(node.name);
    if (node.name === "Number") return text(source, node).includes(".") ? "float" : "int";
    if (node.name === "VariableName") return known.get(text(source, node))?.type || "";
    if (node.name === "ParenthesizedExpression") return nested(node.firstChild.nextSibling);
    if (node.name === "BinaryExpression") {
      const op = text(source, node.firstChild.nextSibling);
      if (op !== "+" && op !== "-") return "";
      const left = nested(node.firstChild);
      if (left !== "date" && left !== "timedelta") return "";
      const right = nested(node.lastChild);
      if (right === "timedelta") return left;
      if (left === "date" && right === "date" && op === "-") return "timedelta";
      if (left === "timedelta" && right === "date" && op === "+") return "date";
      return "";
    }
    if (node.name === "MemberExpression") {
      const owner = nested(node.firstChild);
      if (node.lastChild.name === "Subscript") {
        const sequence = ["str", "bytes", "list", "tuple"].includes(owner.split(":")[0]);
        if (node.lastChild.getChild("Slice")) return sequence ? owner : "";
        if (owner === "str") return "str";
        return sequence || owner === "network" ? elementType(owner) : "";
      }
      const attr = text(source, node.getChild("PropertyName"));
      const fields = fieldsByType.get(owner);
      return fields && Object.hasOwn(fields, attr) ? fields[attr] : "";
    }
    if (node.name === "CallExpression") {
      if (node.firstChild.name === "VariableName") {
        const result = known.get(text(source, node.firstChild))?.result;
        if (result) return result;
      }
      const call = callName(source, node.firstChild, known);
      if (node.firstChild.name === "MemberExpression") {
        const owner = nested(node.firstChild.firstChild);
        if (owner === "network" && networkMethods.has(call)) return networkMethods.get(call);
        if (call === "replace" && (owner === "date" || owner === "bytes")) return owner;
      }
      if (collections.has(call) || call === "next") {
        const args = node.getChild("ArgList");
        const input = call === "filter" ? args?.getChild(",")?.nextSibling : args?.firstChild?.nextSibling;
        const item = elementType(nested(args?.getChild("for") ? args : input));
        return call === "next" ? item : collectionType(collections.get(call), item);
      }
      return returns.get(call) || (methods.has(call) ? call : "");
    }
    return "";
  }

  function collectionType(container, item) {
    return item && item.length < 64 ? container + ":" + item : container;
  }
  function elementType(type) {
    const colon = type.indexOf(":");
    return colon < 0 ? elementTypes.get(type) || "" : type.slice(colon + 1);
  }
  function loopTypes(source, iterable, known, depth) {
    const item = seq => elementType(infer(source, seq, known, depth));
    if (iterable?.name === "CallExpression") {
      const call = callName(source, iterable.firstChild, known);
      const args = iterable.getChild("ArgList");
      const first = args?.firstChild?.nextSibling;
      if (call === "enumerate") return ["int", item(first)];
      if (call === "zip") {
        const types = [];
        for (let arg = first; arg && arg.name !== ")"; arg = arg.nextSibling?.nextSibling) {
          if (arg.nextSibling?.name === "AssignOp") break;
          types.push(item(arg));
        }
        return types;
      }
    }
    return [item(iterable)];
  }
  function loopBindings(source, loop, known, depth = 0) {
    const vars = [];
    let part = loop?.nextSibling;
    for (; part && part.name !== "in"; part = part.nextSibling) {
      if (part.name === "VariableName") vars.push(part);
      if (part.name === "TupleExpression") vars.push(...part.getChildren("VariableName"));
    }
    const iterable = part?.nextSibling;
    if (!iterable) return [];
    const types = loopTypes(source, iterable, known, depth);
    return vars.map((variable, i) => ({
      variable, type: vars.length === types.length ? types[i] : "", availableAfter: iterable.to,
    }));
  }

  function scopeAt(analysis, node, offset) {
    const { source, tree, scopes } = analysis;
    const line = source.lastIndexOf("\n", offset - 1) + 1;
    const empty = !source.slice(line, offset).trim();
    if (empty) {
      // Lezer ends the body before whitespace on the next empty line.
      // Use the preceding statement and the indentation at Ctrl+Space.
      let end = offset;
      while (end && /\s/.test(source[end - 1])) end--;
      node = tree.resolveInner(end, -1);
    }
    for (let p = node; p; p = p.parent) {
      if (p.name !== "Body" && p.name !== "LambdaExpression") continue;
      const scope = scopes.get(p.from);
      if (!scope || offset < scope.start) continue;
      if (empty && (p.name === "LambdaExpression" || offset - line <= scope.indent)) continue;
      return scope;
    }
    return analysis;
  }

  function namesAt(analysis, node, offset) {
    const names = new Map();
    for (let scope = scopeAt(analysis, node, offset); scope; scope = scope.parent) {
      for (let [name, entry] of scope.names) {
        if (names.has(name)) continue;
        // A later reassignment must not change completion on an earlier line.
        while (entry && (entry.availableAfter ?? entry.at) >= offset) entry = entry.previous;
        if (entry) names.set(name, entry);
      }
    }
    // In a comprehension the variable is usable before its "for". Keep this
    // binding local to the expression, even if an outer variable has the same name.
    const scopes = [];
    for (let p = node; p; p = p.parent) {
      if (p.name === "ArgList" || p.name.includes("Comprehension")) scopes.push(p);
    }
    for (const scope of scopes.reverse()) {
      for (const loop of scope.getChildren("for")) {
        for (const { variable, type, availableAfter } of loopBindings(analysis.source, loop, names)) {
          if (offset >= loop.from && offset <= availableAfter) continue;
          const name = text(analysis.source, variable);
          names.set(name, { name, type, at: variable.from, kind: "переменная" });
        }
      }
    }
    return names;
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
    const scopes = new Map();
    const root = { names: new Map() };
    let scope = root;
    // Infer new assignments using bindings known at this point, without
    // copying the entire module each time the student defines a function.
    const known = {
      get(name) {
        for (let s = scope; s; s = s.parent) {
          if (s.names.has(name)) return s.names.get(name);
        }
      },
    };
    const errors = [];
    let lastError = -1;
    const add = (node, kind, options = {}) => {
      if (node?.name !== "VariableName") return;
      const { names } = scope;
      const name = text(source, node);
      // On the right of "addr = addr.packed" the old address is still in scope.
      const availableAfter = node.parent.name === "AssignStatement" ? node.parent.to : node.from;
      names.set(name, { name, kind, type: "", at: node.from, availableAfter, previous: names.get(name), ...options });
    };
    function enterScope(node) {
      const lambda = node.name === "LambdaExpression";
      const owner = lambda ? node : node.parent;
      if (!lambda && !["FunctionDefinition", "ClassDefinition"].includes(owner.name)) return;
      // Method bodies can close over an enclosing function, not the class's
      // namespace. Return to that namespace after leaving the method.
      const parent = scope.isClass ? scope.parent : scope;
      const start = node.getChild(":")?.to ?? node.from;
      const indent = owner.from - source.lastIndexOf("\n", owner.from - 1) - 1;
      scope = { names: new Map(), parent, enclosing: scope, start, indent, isClass: owner.name === "ClassDefinition" };
      scopes.set(node.from, scope);
      const params = owner.getChild("ParamList");
      for (const param of params?.getChildren("VariableName") || []) {
        const before = param.prevSibling?.name;
        if (before && !["(", ",", "*", "**"].includes(before)) continue;
        const type = before === "*" ? "tuple" : before === "**" ? "dict"
          : annotationType(source, param.nextSibling, known);
        add(param, "аргумент", { type });
      }
    }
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
      if (kind === "Body" || kind === "LambdaExpression") {
        enterScope(cursor.node);
      } else if (kind === "AssignStatement") {
        const node = cursor.node;
        const op = node.getChild("AssignOp");
        const rhs = op?.nextSibling;
        const type = annotationType(source, node.getChild("TypeDef"), known) || infer(source, rhs, known);
        for (const name of node.getChildren("VariableName")) {
          if (op && name.from >= op.from) break;
          add(name, "переменная", { type: node.firstChild.nextSibling?.name === "," ? "" : type });
        }
      } else if (kind === "ForStatement") {
        for (const { variable, type, availableAfter } of loopBindings(source, cursor.node.getChild("for"), known)) {
          add(variable, "переменная", { type, availableAfter });
        }
      } else if (kind === "WithStatement") {
        for (let child = cursor.node.firstChild; child; child = child.nextSibling) {
          if (child.name === "as") add(child.nextSibling, "переменная", { type: infer(source, child.prevSibling, known) });
        }
      } else if (kind === "FunctionDefinition" || kind === "ClassDefinition") {
        const node = cursor.node;
        const params = node.getChild("ParamList");
        const signature = params ? text(source, params).slice(1, -1).replace(/\s+/g, " ") : "";
        const result = annotationType(source, node.getChild("TypeDef"), known);
        add(node.getChild("VariableName"), kind === "ClassDefinition" ? "класс" : "функция", { signature, result });
      } else if (kind === "ImportStatement") {
        const { names } = scope;
        const node = cursor.node;
        const from = text(source, node.getChild("from")?.nextSibling);
        for (let part = node.getChild("import")?.nextSibling; part; part = part.nextSibling) {
          if (part.name === "*") {
            for (const name of modules.get(from) || []) {
              names.set(name, { name, kind: memberKind(from, name), at: part.from, signature: signatures.get(name), imported: name, previous: names.get(name) });
            }
          }
          if (part.name !== "VariableName" || part.prevSibling?.name === "as") continue;
          const name = text(source, part);
          const alias = part.nextSibling?.name === "as" ? part.nextSibling.nextSibling : part;
          if (from) add(alias, memberKind(from, name), { signature: signatures.get(name), imported: name });
          else add(alias, "модуль", { type: name });
        }
      }
    }, leave(cursor) {
      if ((cursor.name === "Body" || cursor.name === "LambdaExpression") && scopes.get(cursor.from) === scope) {
        // For a small helper with one unconditional return, the parameters
        // and outer imports are still in scope here. Respect annotations.
        const body = cursor.node;
        if (body.parent?.name === "FunctionDefinition") {
          const stmt = body.firstChild?.nextSibling;
          const fn = scope.enclosing.names.get(text(source, body.parent.getChild("VariableName")));
          if (fn && !fn.result && stmt?.name === "ReturnStatement" && !stmt.nextSibling && !stmt.getChild(",")) {
            fn.result = infer(source, stmt.firstChild.nextSibling, known);
          }
        }
        scope = scope.enclosing;
      }
    }});
    return { source, tree, names: root.names, scopes, errors };
  }

  function completeFile(source, literal, offset, files, manual) {
    // Limit filenames to the first argument of open(). Text in a comment,
    // a mode, an encoding or an unrelated string should stay quiet.
    const args = literal.parent;
    if (args?.name !== "ArgList" || text(source, args.prevSibling) !== "open") return null;
    let prev = literal.prevSibling;
    while (prev?.name === "Comment") prev = prev.prevSibling;
    if (prev?.name !== "(" && !(prev?.name === "AssignOp" && text(source, prev.prevSibling) === "file")) return null;

    const value = text(source, literal);
    const opening = value.match(/^[ru]?(['"])/i);
    if (!opening || value.startsWith(opening[0] + opening[1].repeat(2))) return null;
    const start = literal.from + opening[0].length;
    const closed = value.endsWith(opening[1]) && !literal.lastChild?.type.isError;
    const to = closed ? literal.to - 1 : offset;
    if (offset < start || offset > to || /[\\/]/.test(source.slice(offset, to))) return null;
    const prefix = source.slice(start, offset).split(/[\\/]/).pop();
    const lower = prefix.toLowerCase();
    const choices = [...new Set(files.filter(Boolean))];
    let matches = choices.filter(name => name.toLowerCase().startsWith(lower));
    if (manual && !matches.length) {
      // Ctrl+Space can repair a typo, even when the whole leaf is wrong.
      function score(name) {
        const candidate = name.toLowerCase();
        let same = 0;
        while (same < lower.length && candidate[same] === lower[same]) same++;
        return same;
      }
      matches = choices.sort((a, b) => score(b) - score(a));
    }
    const items = matches.map(name => ({ name, kind: "файл" }));
    return { from: offset - prefix.length, to, prefix, items };
  }

  function complete(analysis, offset, files = [], manual = false) {
    const { source, tree } = analysis;
    let node = tree.resolveInner(offset, -1);
    if (node.name === "Comment" || node.name === "FormatString") return null;
    if (node.name === "String" || node.parent?.name === "String") {
      return completeFile(source, node.name === "String" ? node : node.parent, offset, files, manual);
    }
    const left = source.slice(source.lastIndexOf("\n", offset - 1) + 1, offset);
    const prefix = left.match(wordRE)?.[0] || "";
    const from = offset - prefix.length;
    const lower = prefix.toLowerCase();
    const items = new Map();
    function add(name, kind, type = "", signature) {
      if (!name || items.has(name) || !name.toLowerCase().startsWith(lower)) return;
      if (name === prefix && !manual) return;
      items.set(name, { name, kind, type, signature: (kind === "функция" || kind === "метод" || kind === "импорт")
        ? signature ?? signatures.get(name) : signature });
    }
    const names = namesAt(analysis, node, offset);
    if (source[from - 1] === ".") {
      node = tree.resolveInner(from - 1, 1);
      while (node && node.name !== "MemberExpression") node = node.parent;
      if (!node) return null;
      const owner = text(source, node.firstChild);
      const rawType = infer(source, node.firstChild, names) || (modules.has(owner) || methods.has(owner) ? owner : "");
      const type = rawType.split(":")[0];
      if (modules.has(type)) {
        for (const name of modules.get(type)) add(name, memberKind(type, name), type);
      } else if (fieldsByType.has(type)) {
        // "host" should complete the iterator before the rarely used hostmask.
        if (type === "network" && lower.startsWith("h")) add("hosts", "метод");
        for (const name of Object.keys(fieldsByType.get(type))) add(name, "свойство");
        const choices = type === "network" ? networkMethods.keys() : methods.get(type)?.split(" ");
        for (const name of choices || []) add(name, "метод");
      } else if (["bool", "iterator"].includes(type)) {
        return null;
      } else {
        for (const name of methods.get(type)?.split(" ") || allMethods) add(name, "метод", methods.has(type) ? type : "");
      }
    } else {
      const args = node.name === "ArgList" ? node : node.parent;
      if (args?.name === "ArgList" && returns.get(callName(source, args.prevSibling, names)) === "network"
          && (manual || prefix) && args.getChildren(",").filter(c => c.from < from).length === 1) {
        const before = args.childBefore(from);
        if (before?.name === ",") {
          const key = source.slice(from, args.to).match(/^(\w*)\s*=(?!=)/);
          if (!key) {
            for (const value of ["strict=False", "strict=True"]) add(value, "аргумент");
          } else if (("strict".startsWith(lower) && /^s/i.test(key[1])) || (manual && /^st/i.test(key[1]))) {
            // Complete the keyword alone. The value after '=' belongs to the pupil.
            return { from, prefix, items: [{ name: "strict", kind: "аргумент" }] };
          }
        } else if (before?.name === "AssignOp" && text(source, before.prevSibling) === "strict") {
          for (const value of ["False", "True"]) add(value, "слово");
        }
        if (items.size) return { from, prefix, items: Array.from(items.values()) };
      }
      if (!manual && (prefix.length < 2 || /^\d/.test(prefix) || keywords.includes(prefix) || builtins.includes(prefix))) return null;
      // An import can span lines and contain aliases. Its entries are names,
      // even when a later use of the same symbol should insert a call.
      const statement = node.name === "ImportStatement" ? node : node.parent;
      const importing = statement?.name === "ImportStatement" && statement.getChild("import");
      if (importing && statement.childBefore(from)?.name === "as") return null;
      const module = importing && importing.to <= from && text(source, statement.getChild("from")?.nextSibling);
      if (module) {
        for (const name of modules.get(module) || []) add(name, "импорт", module);
      } else if (/^\s*(?:from|import)\s+[\w, ]*$/.test(left)) {
        for (const name of modules.keys()) add(name, "модуль");
      } else {
        if (/^\s*(?:async\s+)?(?:def|class)\s+\w*$/.test(left)) return null;
        for (const entry of names.values()) {
          if (entry.at !== from) add(entry.name, entry.kind, entry.type?.split(":")[0], entry.signature);
        }
        for (const name of builtins) add(name, "функция");
        for (const name of keywords) add(name, "слово");
      }
    }
    return { from, prefix, items: Array.from(items.values()).slice(0, 80) };
  }

  function missingFileAt(analysis, start, end, files) {
    // When the line calls open() twice, the traceback alone cannot tell
    // which argument to edit. Never move the cursor to a guessed location.
    let calls = 0, target = null;
    const { source, tree } = analysis;
    tree.iterate({ from: start, to: end, enter(cursor) {
      if (cursor.name !== "CallExpression" || cursor.from < start || cursor.from >= end) return;
      const call = cursor.node;
      if (text(source, call.firstChild) !== "open") return;
      calls++;
      const literal = call.getChild("ArgList")?.getChild("String");
      if (!literal) return;
      const match = completeFile(source, literal, literal.to - 1, files, true);
      if (match?.items.length && (!match.prefix || !files.includes(match.prefix))) {
        target = { from: match.from, to: match.to };
      }
    }});
    return calls === 1 ? target : null;
  }

  function definitionAt(analysis, offset) {
    const node = analysis.tree.resolveInner(offset, 1);
    if (node.name !== "VariableName") return null;
    const name = text(analysis.source, node);
    return namesAt(analysis, node, node.to).get(name)?.at ?? null;
  }

  function callAt(analysis, offset) {
    const { source, tree } = analysis;
    const node = tree.resolveInner(offset, -1);
    for (let n = node; n; n = n.parent) {
      if (n.name !== "ArgList" || n.lastChild?.name === ")" && offset >= n.to) continue;
      const name = text(source, n.prevSibling).match(wordRE)?.[0];
      const symbol = n.prevSibling?.name === "VariableName" ? namesAt(analysis, node, offset).get(name) : null;
      let params = symbol ? symbol.signature : signatures.get(name);
      if (!params) return null;
      let index = 0;
      for (let child = n.firstChild; child && child.from < offset; child = child.nextSibling) {
        if (child.name === ",") index++;
      }
      if (!symbol && name === "range" && !index && !n.getChild(",")) params = "stop";
      return { name, params, index };
    }
    return null;
  }

  return { analyze, complete, callAt, definitionAt, missingFileAt };
})();
if (typeof module === "object") module.exports = PythonTools;
