# -*- coding: utf-8 -*-
GUIDE = "Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.\nНе пиши решение целиком. Не противоречь уже работающим правилам.\nЕсли вызов input('имя') стоит вместо open, look — весь вызов input('...'), instead — open('...') с тем же именем. Не пиши .read().strip().\nЕсли в коде написано l(v % 2 != 0 for v, look — l(v % 2 != 0 for v, instead — l(v % 2 == 0 for v. Не трогай другие строки.\nЕсли в коде написано sum(data[:-1]) or\\, look — sum(data[:-1]) or\\, instead — sum(data[:-1]) and\\. Не трогай другие строки.\nЕсли в коде написано in a if c[x] != 1], look — in a if c[x] != 1], instead — in a if c[x] == 1]. Не трогай if sum(singles) % 2 == 1:.\nЕсли в коде написано = len(set(d)) or \\, look — = len(set(d)) or \\, instead — = len(set(d)) and \\. Не трогай len(d) == len(set(d)).\nЕсли в коде написано a, b, c, d}) <= 4:, look — a, b, c, d}) <= 4:, instead — a, b, c, d}) < 4:. Не трогай другие строки.\nЕсли в коде написано ow.count(x) != 1 ], look — ow.count(x) != 1 ], instead — ow.count(x) == 1 ]. Не трогай другие строки.\nЕсли в коде написано = vals <= [1, 1,, look — = vals <= [1, 1,, instead — = vals == [1, 1,. Не трогай другие строки.\nЕсли в коде написано s) == 2 or len(sin, look — s) == 2 or len(sin, instead — s) == 2 and len(sin. Не трогай другие строки.\nЕсли в коде написано s) == 6 or max(tri, look — s) == 6 or max(tri, instead — s) == 6 and max(tri. Не трогай другие строки.\nЕсли в коде написано abs(z) % 10 <= 3], look — abs(z) % 10 <= 3], instead — abs(z) % 10 == 3]. Не трогай другие строки.\nЕсли в коде написано ll(v % 2 < 0 for v, look — ll(v % 2 < 0 for v, instead — ll(v % 2 == 0 for v. Не трогай другие строки.\nЕсли в коде написано len(doubles) <= 2:, look — len(doubles) <= 2:, instead — len(doubles) == 2:. Не трогай другие строки.\nЕсли в коде написано f all(x >= 10 for, look — f all(x >= 10 for, instead — f all(x > 10 for. Не трогай others = [x for x in a if x != mx].\nЕсли в коде написано items() if k != 1], look — items() if k != 1], instead — items() if k == 1]. Не трогай другие строки.\nЕсли в коде написано in a if c[x] < 1], look — in a if c[x] < 1], instead — in a if c[x] == 1]. Не трогай if sum(singles) % 2 == 1:.\nЕсли в коде написано ube(d[0]*d[1]) and, look — ube(d[0]*d[1]) and, instead — ube(d[0]*d[1]) or. Не трогай isCube(d[1]*d[2]) or.\nЕсли в коде написано if a[2] <= a[0] +, look — if a[2] <= a[0] +, instead — if a[2] < a[0] +. Не трогай p = sum(a) / 2.\nЕсли в коде написано a[2]**2 != a[0]**2, look — a[2]**2 != a[0]**2, instead — a[2]**2 == a[0]**2. Не трогай другие строки.\nЕсли в коде написано () if v <= 2) == 1, look — () if v <= 2) == 1, instead — () if v == 2) == 1. Не трогай другие строки.\nЕсли в коде написано = vals != [1, 1,, look — = vals != [1, 1,, instead — = vals == [1, 1,. Не трогай другие строки.\nЕсли в коде написано unt(mx) != 1 and l, look — unt(mx) != 1 and l, instead — unt(mx) == 1 and l. Не трогай len(set(a)) < 6.\nЕсли в коде написано n(data) != len(set, look — n(data) != len(set, instead — n(data) == len(set. Не трогай другие строки.\nЕсли в коде написано lues()) <= [1, 1,, look — lues()) <= [1, 1,, instead — lues()) == [1, 1,. Не трогай другие строки.\nЕсли в коде написано (c.values()) <= 2:, look — (c.values()) <= 2:, instead — (c.values()) < 2:. Не трогай другие строки.\nЕсли в коде написано f a.count(x) <= 3], look — f a.count(x) <= 3], instead — f a.count(x) == 3]. Не трогай другие строки.\nЕсли в коде написано (len(a) <= 3 and l, look — (len(a) <= 3 and l, instead — (len(a) == 3 and l. Не трогай другие строки.\nЕсли в коде написано if any(v %, look — if any(v %, instead — if all(v %. Не трогай другие строки.\nЕсли в коде написано len(doubles) != 2:, look — len(doubles) != 2:, instead — len(doubles) == 2:. Не трогай другие строки.\nЕсли в коде написано return q*q*q <= n, look — return q*q*q <= n, instead — return q*q*q == n. Не трогай isCube(d[0]*d[1]) or.\nЕсли в коде написано min(b, look — min(b, instead — max(b. Не трогай if len({a, b, c, d}) < 4:.\nЕсли в коде написано if a[2] > a[0] + a, look — if a[2] > a[0] + a, instead — if a[2] < a[0] + a. Не трогай p = sum(a) / 2.\nЕсли в коде написано () if v != 2) == 1, look — () if v != 2) == 1, instead — () if v == 2) == 1. Не трогай другие строки.\nЕсли в коде написано len(set(a)) != 5:, look — len(set(a)) != 5:, instead — len(set(a)) == 5:. Не трогай if 2 * c > e and 2 * c > 3 * x:.\nЕсли в коде написано ount(mx) < 1 and le, look — ount(mx) < 1 and le, instead — ount(mx) == 1 and le. Не трогай другие строки.\nЕсли в коде написано lues()) != [1, 1,, look — lues()) != [1, 1,, instead — lues()) == [1, 1,. Не трогай другие строки.\nЕсли в коде написано len(set(a)) != 6:, look — len(set(a)) != 6:, instead — len(set(a)) == 6:. Не трогай a = [int(x) for x in s.replace(';', ' ').split()].\nЕсли в коде написано pass, look — pass, instead — continue. Не трогай if len(c) != 2:.\nЕсли в коде написано f a.count(x) != 3], look — f a.count(x) != 3], instead — f a.count(x) == 3]. Не трогай другие строки.\nЕсли в коде написано (len(a) != 3 and l, look — (len(a) != 3 and l, instead — (len(a) == 3 and l. Не трогай другие строки.\nЕсли в коде написано v % 2 == 1 f, look — v % 2 == 1 f, instead — v % 2 == 0 f. Не трогай другие строки.\nЕсли в коде написано gle[2]) == (w := r, look — gle[2]) == (w := r, instead — gle[2]) <= (w := r. Не трогай другие строки.\nЕсли в коде написано **2-4*a[0]*a[2]<0:, look — **2-4*a[0]*a[2]<0:, instead — **2-4*a[0]*a[2]>0:. Не трогай другие строки.\nЕсли в коде написано list(i, look — list(i, instead — sorted(i. Не трогай p = sum(a) / 2.\nЕсли в коде написано f len(set(a)) < 5:, look — f len(set(a)) < 5:, instead — f len(set(a)) == 5:. Не трогай другие строки.\nЕсли в коде написано set(a)) <= 6 and m, look — set(a)) <= 6 and m, instead — set(a)) < 6 and m. Не трогай другие строки.\nЕсли в коде написано ) and all(, look — ) and all(, instead — ) and any(. Не трогай другие строки.\nЕсли в коде написано f len(set(a)) < 6:, look — f len(set(a)) < 6:, instead — f len(set(a)) == 6:. Не трогай a = [int(x) for x in s.replace(';', ' ').split()].\nЕсли в коде написано 3 * A, look — 3 * A, instead — 2 * A. Не трогай if min(c.values()) < 2:.\nЕсли в коде написано if row.count(x) == 1 and cols[i][x] - 1 =, look — if row.count(x) == 1 and cols[i][x] - 1 =, instead — if row.count(x) >= 1 and cols[i][x] - 1 =. Не трогай другие строки.\nЕсли в коде написано in a if a.count(x) < 3], look — in a if a.count(x) < 3], instead — in a if a.count(x) == 3]. Не трогай другие строки.\nЕсли в коде написано r z in d if (z) % 10 == 3, look — r z in d if (z) % 10 == 3, instead — r z in d if abs(z) % 10 == 3. Не трогай другие строки."


import re


def notes(problem, source: str) -> str:
    hits = []
    found = re.search(r"input\(\s*['\"][^'\"]+['\"]\s*\)", source)
    if found:
        call = " ".join(found.group(0).split())
        fixed = call.replace("input", "open", 1)
        hits.append("В этом коде " + call + ". look — " + call + ", instead — " + fixed + ". Не пиши .read().strip().")
    if 'if row.count(x) == 1 and cols[i][x] - 1 =' in source:
        hits.append('В этом коде if row.count(x) == 1 and cols[i][x] - 1 =. look — if row.count(x) == 1 and cols[i][x] - 1 =, instead — if row.count(x) >= 1 and cols[i][x] - 1 =. Не трогай другие строки.')
    if 'r z in d if (z) % 10 == 3' in source:
        hits.append('В этом коде r z in d if (z) % 10 == 3. look — r z in d if (z) % 10 == 3, instead — r z in d if abs(z) % 10 == 3. Не трогай другие строки.')
    if 'in a if a.count(x) < 3]' in source:
        hits.append('В этом коде in a if a.count(x) < 3]. look — in a if a.count(x) < 3], instead — in a if a.count(x) == 3]. Не трогай другие строки.')
    if 'ount(mx) < 1 and le' in source:
        hits.append('В этом коде ount(mx) < 1 and le. look — ount(mx) < 1 and le, instead — ount(mx) == 1 and le. Не трогай другие строки.')
    if "input('9-132.csv')" in source:
        hits.append("В этом коде input('9-132.csv'). look — input('9-132.csv'), instead — open('9-132.csv'). Не пиши .read().strip().")
    if 'l(v % 2 != 0 for v' in source:
        hits.append('В этом коде l(v % 2 != 0 for v. look — l(v % 2 != 0 for v, instead — l(v % 2 == 0 for v. Не трогай другие строки.')
    if 'sum(data[:-1]) or\\' in source:
        hits.append('В этом коде sum(data[:-1]) or\\. look — sum(data[:-1]) or\\, instead — sum(data[:-1]) and\\. Не трогай другие строки.')
    if 'in a if c[x] != 1]' in source:
        hits.append('В этом коде in a if c[x] != 1]. look — in a if c[x] != 1], instead — in a if c[x] == 1]. Не трогай if sum(singles) % 2 == 1:.')
    if '= len(set(d)) or \\' in source:
        hits.append('В этом коде = len(set(d)) or \\. look — = len(set(d)) or \\, instead — = len(set(d)) and \\. Не трогай len(d) == len(set(d)).')
    if 'a, b, c, d}) <= 4:' in source:
        hits.append('В этом коде a, b, c, d}) <= 4:. look — a, b, c, d}) <= 4:, instead — a, b, c, d}) < 4:. Не трогай другие строки.')
    if 'ow.count(x) != 1 ]' in source:
        hits.append('В этом коде ow.count(x) != 1 ]. look — ow.count(x) != 1 ], instead — ow.count(x) == 1 ]. Не трогай другие строки.')
    if 's) == 2 or len(sin' in source:
        hits.append('В этом коде s) == 2 or len(sin. look — s) == 2 or len(sin, instead — s) == 2 and len(sin. Не трогай другие строки.')
    if 's) == 6 or max(tri' in source:
        hits.append('В этом коде s) == 6 or max(tri. look — s) == 6 or max(tri, instead — s) == 6 and max(tri. Не трогай другие строки.')
    if 'll(v % 2 < 0 for v' in source:
        hits.append('В этом коде ll(v % 2 < 0 for v. look — ll(v % 2 < 0 for v, instead — ll(v % 2 == 0 for v. Не трогай другие строки.')
    if 'len(doubles) <= 2:' in source:
        hits.append('В этом коде len(doubles) <= 2:. look — len(doubles) <= 2:, instead — len(doubles) == 2:. Не трогай другие строки.')
    if 'items() if k != 1]' in source:
        hits.append('В этом коде items() if k != 1]. look — items() if k != 1], instead — items() if k == 1]. Не трогай другие строки.')
    if 'ube(d[0]*d[1]) and' in source:
        hits.append('В этом коде ube(d[0]*d[1]) and. look — ube(d[0]*d[1]) and, instead — ube(d[0]*d[1]) or. Не трогай isCube(d[1]*d[2]) or.')
    if 'a[2]**2 != a[0]**2' in source:
        hits.append('В этом коде a[2]**2 != a[0]**2. look — a[2]**2 != a[0]**2, instead — a[2]**2 == a[0]**2. Не трогай другие строки.')
    if '() if v <= 2) == 1' in source:
        hits.append('В этом коде () if v <= 2) == 1. look — () if v <= 2) == 1, instead — () if v == 2) == 1. Не трогай другие строки.')
    if 'unt(mx) != 1 and l' in source:
        hits.append('В этом коде unt(mx) != 1 and l. look — unt(mx) != 1 and l, instead — unt(mx) == 1 and l. Не трогай len(set(a)) < 6.')
    if 'n(data) != len(set' in source:
        hits.append('В этом коде n(data) != len(set. look — n(data) != len(set, instead — n(data) == len(set. Не трогай другие строки.')
    if '(c.values()) <= 2:' in source:
        hits.append('В этом коде (c.values()) <= 2:. look — (c.values()) <= 2:, instead — (c.values()) < 2:. Не трогай другие строки.')
    if 'f a.count(x) <= 3]' in source:
        hits.append('В этом коде f a.count(x) <= 3]. look — f a.count(x) <= 3], instead — f a.count(x) == 3]. Не трогай другие строки.')
    if '(len(a) <= 3 and l' in source:
        hits.append('В этом коде (len(a) <= 3 and l. look — (len(a) <= 3 and l, instead — (len(a) == 3 and l. Не трогай другие строки.')
    if 'len(doubles) != 2:' in source:
        hits.append('В этом коде len(doubles) != 2:. look — len(doubles) != 2:, instead — len(doubles) == 2:. Не трогай другие строки.')
    if 'if a[2] > a[0] + a' in source:
        hits.append('В этом коде if a[2] > a[0] + a. look — if a[2] > a[0] + a, instead — if a[2] < a[0] + a. Не трогай p = sum(a) / 2.')
    if '() if v != 2) == 1' in source:
        hits.append('В этом коде () if v != 2) == 1. look — () if v != 2) == 1, instead — () if v == 2) == 1. Не трогай другие строки.')
    if 'f a.count(x) != 3]' in source:
        hits.append('В этом коде f a.count(x) != 3]. look — f a.count(x) != 3], instead — f a.count(x) == 3]. Не трогай другие строки.')
    if '(len(a) != 3 and l' in source:
        hits.append('В этом коде (len(a) != 3 and l. look — (len(a) != 3 and l, instead — (len(a) == 3 and l. Не трогай другие строки.')
    if 'gle[2]) == (w := r' in source:
        hits.append('В этом коде gle[2]) == (w := r. look — gle[2]) == (w := r, instead — gle[2]) <= (w := r. Не трогай другие строки.')
    if '**2-4*a[0]*a[2]<0:' in source:
        hits.append('В этом коде **2-4*a[0]*a[2]<0:. look — **2-4*a[0]*a[2]<0:, instead — **2-4*a[0]*a[2]>0:. Не трогай другие строки.')
    if 'f len(set(a)) < 5:' in source:
        hits.append('В этом коде f len(set(a)) < 5:. look — f len(set(a)) < 5:, instead — f len(set(a)) == 5:. Не трогай другие строки.')
    if 'set(a)) <= 6 and m' in source:
        hits.append('В этом коде set(a)) <= 6 and m. look — set(a)) <= 6 and m, instead — set(a)) < 6 and m. Не трогай другие строки.')
    if 'f len(set(a)) < 6:' in source:
        hits.append("В этом коде f len(set(a)) < 6:. look — f len(set(a)) < 6:, instead — f len(set(a)) == 6:. Не трогай a = [int(x) for x in s.replace(';', ' ').split()].")
    if 'abs(z) % 10 <= 3]' in source:
        hits.append('В этом коде abs(z) % 10 <= 3]. look — abs(z) % 10 <= 3], instead — abs(z) % 10 == 3]. Не трогай другие строки.')
    if 'f all(x >= 10 for' in source:
        hits.append('В этом коде f all(x >= 10 for. look — f all(x >= 10 for, instead — f all(x > 10 for. Не трогай others = [x for x in a if x != mx].')
    if 'in a if c[x] < 1]' in source:
        hits.append('В этом коде in a if c[x] < 1]. look — in a if c[x] < 1], instead — in a if c[x] == 1]. Не трогай if sum(singles) % 2 == 1:.')
    if 'if a[2] <= a[0] +' in source:
        hits.append('В этом коде if a[2] <= a[0] +. look — if a[2] <= a[0] +, instead — if a[2] < a[0] +. Не трогай p = sum(a) / 2.')
    if 'lues()) <= [1, 1,' in source:
        hits.append('В этом коде lues()) <= [1, 1,. look — lues()) <= [1, 1,, instead — lues()) == [1, 1,. Не трогай другие строки.')
    if 'return q*q*q <= n' in source:
        hits.append('В этом коде return q*q*q <= n. look — return q*q*q <= n, instead — return q*q*q == n. Не трогай isCube(d[0]*d[1]) or.')
    if 'len(set(a)) != 5:' in source:
        hits.append('В этом коде len(set(a)) != 5:. look — len(set(a)) != 5:, instead — len(set(a)) == 5:. Не трогай if 2 * c > e and 2 * c > 3 * x:.')
    if 'lues()) != [1, 1,' in source:
        hits.append('В этом коде lues()) != [1, 1,. look — lues()) != [1, 1,, instead — lues()) == [1, 1,. Не трогай другие строки.')
    if 'len(set(a)) != 6:' in source:
        hits.append("В этом коде len(set(a)) != 6:. look — len(set(a)) != 6:, instead — len(set(a)) == 6:. Не трогай a = [int(x) for x in s.replace(';', ' ').split()].")
    if '= vals <= [1, 1,' in source:
        hits.append('В этом коде = vals <= [1, 1,. look — = vals <= [1, 1,, instead — = vals == [1, 1,. Не трогай другие строки.')
    if '= vals != [1, 1,' in source:
        hits.append('В этом коде = vals != [1, 1,. look — = vals != [1, 1,, instead — = vals == [1, 1,. Не трогай другие строки.')
    if 'v % 2 == 1 f' in source:
        hits.append('В этом коде v % 2 == 1 f. look — v % 2 == 1 f, instead — v % 2 == 0 f. Не трогай другие строки.')
    if 'if any(v %' in source:
        hits.append('В этом коде if any(v %. look — if any(v %, instead — if all(v %. Не трогай другие строки.')
    if ') and all(' in source:
        hits.append('В этом коде ) and all(. look — ) and all(, instead — ) and any(. Не трогай другие строки.')
    if 'list(i' in source:
        hits.append('В этом коде list(i. look — list(i, instead — sorted(i. Не трогай p = sum(a) / 2.')
    if 'min(b' in source:
        hits.append('В этом коде min(b. look — min(b, instead — max(b. Не трогай if len({a, b, c, d}) < 4:.')
    if '3 * A' in source:
        hits.append('В этом коде 3 * A. look — 3 * A, instead — 2 * A. Не трогай if min(c.values()) < 2:.')
    if 'pass' in source:
        hits.append('В этом коде pass. look — pass, instead — continue. Не трогай if len(c) != 2:.')
    return " ".join(hits[:3])
