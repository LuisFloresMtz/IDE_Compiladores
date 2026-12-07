# IDE Compiladores

IDE de escritorio para análisis léxico, sintáctico, semántico y generación de código intermedio, construido con Python y PySide6.

---

## Requisitos

- Python 3.11+
- pip

---

## Instalación

### 1. Clonar el repositorio

```bash
git clone https://github.com/LuisFloresMtz/IDE_Compiladores
cd ide-compiladores
```

### 2. Crear el entorno virtual

```bash
python -m venv venv
```

### 3. Activar el entorno virtual

**Windows:**
```bash
venv\Scripts\activate
```

**macOS / Linux:**
```bash
source venv/bin/activate
```

### 4. Instalar dependencias

```bash
pip install -r requirements.txt
```

---

## Ejecución

```bash
python main.py
```

## Desactivar el entorno virtual

```bash
deactivate
```
---

## Fase final: generación de código TM y ejecución

| Archivo | Equivale a (TINY) | Qué hace |
|---|---|---|
| `code_generator/code.py` | `code.c` / `code.h` | Registros (pc=7, mp=6, gp=5, ac=0, ac1=1) y emisión: `emitRO`, `emitRM`, `emitSkip`, `emitBackup`, `emitRestore`, `emitRM_Abs` |
| `code_generator/cgen.py` | `cgen.c` / `cgen.h` | `codeGen`: recorre el árbol anotado (`cGen`, `genStmt`, `genExp`) y elige instrucciones TM; usa la dirección de la tabla de símbolos (`tabla.buscar`, como `st_lookup`) |
| `code_generator/intermedio.py` | `intermedio.c` | Código de tres direcciones (`.ci`), solo didáctico |
| `code_generator/compilar.py` | `main.c` | Encadena las fases; genera `.tm` y `.ci` solo si no hubo errores |
| `tm_simulator/tm.py` | `tm.c` | Simulador TM que carga el `.tm` generado y lo ejecuta |

En el IDE: **Compilar → Código Intermedio** muestra el `.tm` (dirección, instrucción, operandos) y el `.ci` en su propia pestaña; **Ejecutar (F10)** recompila el programa del editor, carga el `.tm` en la TM y pide en la pestaña *Ejecución* los valores de `cin`. Los archivos se escriben junto al fuente (o en `salida/` si no está guardado).

Desde terminal:

```bash
python -m code_generator.compilar tests/ejercicios/fibonacci.txt   # genera .tm y .ci
python -m tm_simulator.tm tests/ejercicios/fibonacci.tm             # lo ejecuta
```

### Correspondencia de nodos

| TINY | Proyecto | Traducción |
|---|---|---|
| `AssignK` | `asignacion` | expresión → `ST ac,dir(gp)` |
| `ReadK` | `cin` | `IN` (int/bool) o `INF` (float) + `ST` |
| `WriteK` | `cout` | `OUT` por expresión, `OUTC` por carácter de cadena, salto de línea al final |
| `IfK` | `if` (`entonces`, `else`) | `JEQ` al else y `LDA pc` al final, resueltos con `emitSkip`/`emitBackup` |
| `RepeatK` | `do_until` | cuerpo, condición, `JEQ` al inicio |
| — | `do_while` | cuerpo, condición, `JNE` al inicio |
| — | `while` | condición, `JEQ` a la salida, cuerpo, `LDA pc` al inicio |
| — | `incremento` (`++`/`--`) | `LD`, `LDA ac,±1(ac)`, `ST` |
| `ConstK` / `IdK` | `numero`, `bool` / `id` | `LDC` / `LD ac,dir(gp)` |
| `OpK` `+ - * /` | `operador` | `ADD SUB MUL`; `/` es `DIV` (int) o `DIVF` (float) |
| `OpK` `< =` | `< <= > >= == !=` | `SUB` + `JLT JLE JGT JGE JEQ JNE` |
| — | `%` | `a - (a/b)*b` con `DIV`, `MUL`, `SUB` |
| — | `^` | ciclo de `MUL` (exponente entero; si es negativo, 1/resultado) |
| — | `&&` `\|\|` `!` | cortocircuito con `JEQ`/`JNE` |

### Extensiones de la TM

El lenguaje tiene `float` y cadenas, y la TM original solo maneja enteros, así que el simulador agrega: registros y memoria con valores reales, `LDC` con constante real, `DIVF` (división real), `INF` (leer real) y `OUTC` (imprimir carácter). `OUT` imprime el valor sin salto de línea. Un programa solo con `int` y sin cadenas usa únicamente las instrucciones originales.

### Limitaciones conocidas

- No hay menos unario: `-1` se escribe `0 - 1`.
- No hay arreglos; los ejercicios con tablas se resuelven con variables y ciclos.
- `cout` acepta a lo más dos partes (`"texto" << expr` o `expr << "texto"`), como define la gramática.
- El exponente de `^` debe ser entero.
