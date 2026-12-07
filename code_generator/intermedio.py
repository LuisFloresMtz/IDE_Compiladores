"""Código intermedio de tres direcciones (equivalente a intermedio.c de la
extensión didáctica de TINY).

Recorre el mismo árbol anotado que cgen.py y produce instrucciones con
temporales (t1, t2, …) y etiquetas simbólicas (L1, L2, …). Es una salida para
estudio (archivo .ci): NO es la entrada de la TM, que ejecuta el .tm.

Formas que se emiten:
    x = y op z          x = y           x = op y
    if_false x goto L   if_true x goto L    goto L      L:
    read x              write x         write "texto"   writeln     halt
"""

from code_generator.cgen import _hijos


class GeneradorIntermedio:
    def __init__(self):
        self.lineas = []
        self.n_temp = 0
        self.n_etq = 0

    def temp(self):
        self.n_temp += 1
        return f"t{self.n_temp}"

    def etiqueta(self):
        self.n_etq += 1
        return f"L{self.n_etq}"

    def emit(self, texto):
        self.lineas.append(f"    {texto}")

    def emit_etq(self, etq):
        self.lineas.append(f"{etq}:")

    # ── Sentencias ──────────────────────────────────────────────────────────
    def bloque(self, n):
        if n is None:
            return
        for h in _hijos(n):
            self.sentencia(h)

    def sentencia(self, t):
        tipo = t.type
        hijos = _hijos(t)
        if tipo == 'declaracion_variable':
            nombres = ', '.join(h.value for h in hijos if h.type == 'id')
            self.lineas.append(f"    # declara {t.value} {nombres}")
        elif tipo == 'asignacion':
            self.emit(f"{hijos[0].value} = {self.expr(hijos[1])}")
        elif tipo == 'incremento':
            v = hijos[0].value
            self.emit(f"{v} = {v} {'+' if t.value == '++' else '-'} 1")
        elif tipo == 'cin':
            self.emit(f"read {hijos[0].value}")
        elif tipo == 'cout':
            for p in hijos:
                if p.type == 'cadena':
                    self.emit(f"write {p.value}")
                else:
                    self.emit(f"write {self.expr(p)}")
            self.emit("writeln")
        elif tipo == 'if':
            cond = next(h for h in hijos if h.type not in ('entonces', 'else'))
            entonces = next((h for h in hijos if h.type == 'entonces'), None)
            sino = next((h for h in hijos if h.type == 'else'), None)
            l_else = self.etiqueta()
            self.emit(f"if_false {self.expr(cond)} goto {l_else}")
            self.bloque(entonces)
            if sino is not None:
                l_fin = self.etiqueta()
                self.emit(f"goto {l_fin}")
                self.emit_etq(l_else)
                self.bloque(sino)
                self.emit_etq(l_fin)
            else:
                self.emit_etq(l_else)
        elif tipo == 'while':
            cond = next(h for h in hijos if h.type != 'cuerpo')
            cuerpo = next((h for h in hijos if h.type == 'cuerpo'), None)
            l_ini, l_fin = self.etiqueta(), self.etiqueta()
            self.emit_etq(l_ini)
            self.emit(f"if_false {self.expr(cond)} goto {l_fin}")
            self.bloque(cuerpo)
            self.emit(f"goto {l_ini}")
            self.emit_etq(l_fin)
        elif tipo in ('do_while', 'do_until'):
            cuerpo = next((h for h in hijos if h.type == 'cuerpo'), None)
            cond = next(h for h in hijos if h.type != 'cuerpo')
            l_ini = self.etiqueta()
            self.emit_etq(l_ini)
            self.bloque(cuerpo)
            salto = 'if_true' if tipo == 'do_while' else 'if_false'
            self.emit(f"{salto} {self.expr(cond)} goto {l_ini}")

    # ── Expresiones: devuelven la dirección (variable, constante o temporal) ─
    def expr(self, t):
        if t.type in ('numero', 'id', 'bool'):
            return t.value
        if t.type == 'operador_unario':
            a = self.expr(_hijos(t)[0])
            r = self.temp()
            self.emit(f"{r} = {t.value} {a}")
            return r
        izq, der = _hijos(t)[0], _hijos(t)[1]
        a = self.expr(izq)
        b = self.expr(der)
        r = self.temp()
        self.emit(f"{r} = {a} {t.value} {b}")
        return r


def generarCodigoIntermedio(raiz, destino=None):
    """Devuelve el texto del .ci; si se da `destino` (ruta), también lo escribe."""
    g = GeneradorIntermedio()
    g.lineas.append("# Código intermedio de tres direcciones")
    g.bloque(raiz)
    g.emit("halt")
    texto = '\n'.join(g.lineas) + '\n'
    if destino:
        with open(destino, 'w', encoding='utf-8') as f:
            f.write(texto)
    return texto
