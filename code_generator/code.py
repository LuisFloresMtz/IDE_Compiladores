"""Utilidades de emisión de instrucciones TM (equivalente a code.c / code.h de
TINY, Louden).

Convenciones de registros (code.h):
    pc  = 7   contador de programa
    mp  = 6   apuntador a memoria (tope); los temporales se guardan en -k(mp)
    gp  = 5   base de las variables globales; cada variable vive en dir(gp)
    ac  = 0   acumulador
    ac1 = 1   segundo acumulador
Extensión del proyecto: los registros 2, 3 y 4 se usan como auxiliares en
las secuencias de «%» y «^», que TM no tiene como instrucción.

Las instrucciones se guardan por posición (loc) porque emitBackup permite
regresar a huecos reservados con emitSkip; al final se escriben en orden.
El formato de cada línea es el mismo que produce code.c:
    "%3d:  %5s  %d,%d,%d"      instrucciones RO (registro-registro)
    "%3d:  %5s  %d,%d(%d)"     instrucciones RM (registro-memoria)
"""

pc = 7
mp = 6
gp = 5
ac = 0
ac1 = 1
aux1 = 2
aux2 = 3
aux3 = 4


def _num(v):
    """Desplazamiento/constante como texto (entero o real)."""
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e15:
            return f"{v:.1f}"
        return repr(v)
    return str(v)


class Emisor:
    def __init__(self, trace=True):
        self.trace = trace          # TraceCode: escribe comentarios
        self.emitLoc = 0            # posición de la instrucción actual
        self.highEmitLoc = 0        # posición más alta emitida
        self.instr = {}             # loc -> (texto instrucción, comentario)
        self.comentarios = {}       # loc -> [comentarios que preceden a loc]
        self.encabezado = []

    # ── code.c ──────────────────────────────────────────────────────────────
    def emitComment(self, c):
        if self.trace:
            self.comentarios.setdefault(self.emitLoc, []).append(c)

    def _guardar(self, texto, c):
        self.instr[self.emitLoc] = (texto, c if self.trace else '')
        self.emitLoc += 1
        if self.highEmitLoc < self.emitLoc:
            self.highEmitLoc = self.emitLoc

    def emitRO(self, op, r, s, t, c=''):
        self._guardar(f"{op:>5s}  {r},{s},{t}", c)

    def emitRM(self, op, r, d, s, c=''):
        self._guardar(f"{op:>5s}  {r},{_num(d)}({s})", c)

    def emitSkip(self, howMany):
        i = self.emitLoc
        self.emitLoc += howMany
        if self.highEmitLoc < self.emitLoc:
            self.highEmitLoc = self.emitLoc
        return i

    def emitBackup(self, loc):
        if loc > self.highEmitLoc:
            self.emitComment("BUG in emitBackup")
        self.emitLoc = loc

    def emitRestore(self):
        self.emitLoc = self.highEmitLoc

    def emitRM_Abs(self, op, r, a, c=''):
        """Convierte la dirección absoluta `a` en desplazamiento relativo a pc."""
        self._guardar(f"{op:>5s}  {r},{a - (self.emitLoc + 1)}({pc})", c)

    # ── Salida ──────────────────────────────────────────────────────────────
    def texto(self):
        lineas = [f"* {c}" for c in self.encabezado]
        for loc in range(self.highEmitLoc + 1):
            for c in self.comentarios.get(loc, []):
                lineas.append(f"* {c}")
            if loc in self.instr:
                ins, c = self.instr[loc]
                linea = f"{loc:3d}:  {ins}"
                if c:
                    linea += f" \t{c}"
                lineas.append(linea)
        return '\n'.join(lineas) + '\n'

    def instrucciones(self):
        """[(loc, opcode, operandos, comentario)] en orden de dirección."""
        filas = []
        for loc in sorted(self.instr):
            ins, c = self.instr[loc]
            op, _, args = ins.strip().partition(' ')
            filas.append((loc, op, args.strip(), c))
        return filas
