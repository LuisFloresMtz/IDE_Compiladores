from PySide6.QtWidgets import (QMainWindow, QLabel, QFileDialog, QMessageBox, QTabWidget,
                               QDockWidget)
from PySide6.QtCore import Qt, QTimer
import os

from editor.tab_editor import TabEditor
from ui.panels import OutputPanels
from ui.sidebar import FileExplorer
from ui.top_bar import create_top_bar, COLORS
from ui.menu_bar import create_menu_bar
from ui.tool_bar import create_toolbar
from lexical_analyzer.lexical_analyzer import (
    tokenize_with_positions, tokenize_with_lines, operator_category,
)
from syntactic_analyzer.parser import parse_tokens
from syntactic_analyzer.tree_view import SyntaxTreePanel
from semantic_analyzer.semantic import analizar, volcar_arbol, formatear_errores
from semantic_analyzer.annotated_tree_view import AnnotatedTreePanel
from code_generator.compilar import compilar, rutas_salida
from tm_simulator.tm import MaquinaTM, ErrorCarga, OK, ESPERA_ENTRADA, MENSAJES

PROYECTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASOS_POR_TANDA = 200_000       # instrucciones TM por tanda (la UI no se congela)
MAX_PASOS = 50_000_000          # tope para detectar ciclos infinitos

TIPO_ES = {
    'KEYWORD':        'PALABRA RESERVADA',
    'IDENTIFIER':     'IDENTIFICADOR',
    'INTEGER':        'ENTERO',
    'FLOAT':          'REAL',
    'STRING_LITERAL': 'CADENA',
    'DELIMITER':      'DELIMITADOR',
}

MAIN_STYLE = f"""
QMainWindow {{
    background-color: {COLORS['bg_dark']};
}}
QStatusBar {{
    background-color: {COLORS['bg_bar']};
    color: {COLORS['text_dim']};
    border-top: 1px solid {COLORS['border']};
    font-family: 'Segoe UI', sans-serif;
    font-size: 12px;
}}
QDockWidget {{
    background: {COLORS['bg_dark']};
}}
/* Pestañas de los paneles acoplados (AST original / AST anotado) */
QMainWindow > QTabBar::tab {{
    background: {COLORS['bg_bar']};
    color: {COLORS['text_dim']};
    font-family: 'Segoe UI', sans-serif;
    font-size: 12px;
    padding: 6px 16px;
    border: none;
    border-bottom: 2px solid transparent;
}}
QMainWindow > QTabBar::tab:hover {{
    background: {COLORS['bg_hover']};
    color: {COLORS['text']};
}}
QMainWindow > QTabBar::tab:selected {{
    color: {COLORS['accent']};
    border-bottom: 2px solid {COLORS['accent']};
}}
"""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("IDE Compiladores")
        self.resize(1280, 760)
        self.setMinimumSize(800, 500)

        # ── Estilos globales ──────────────────────────────────────────────────
        self.setStyleSheet(MAIN_STYLE)

        # ── Editor central (tabs) ─────────────────────────────────────────────
        self.tabeditor = TabEditor()
        self.setCentralWidget(self.tabeditor)

        editor = self.tabeditor.current_editor()
        if editor:
            editor.cursorPositionInfo.connect(self.update_cursor_position)

        # ── Panel inferior (consola) ──────────────────────────────────────────
        self.output_panel = OutputPanels(self)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.output_panel)
        self.resizeDocks([self.output_panel], [200], Qt.Orientation.Vertical)

        # ── Sidebar (explorador de archivos) ──────────────────────────────────
        self.sidebar = FileExplorer(self)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.sidebar)
        self.resizeDocks([self.sidebar], [220], Qt.Orientation.Horizontal)
        self.sidebar.tree.doubleClicked.connect(self.open_file_from_sidebar)

        # ── Panel derecho (árbol sintáctico) ──────────────────────────────────
        self.tree_panel = SyntaxTreePanel(self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.tree_panel)
        self.resizeDocks([self.tree_panel], [360], Qt.Orientation.Horizontal)
        self.tree_panel.hide()   # oculto hasta el primer análisis sintáctico

        # ── Panel derecho (árbol anotado), en pestaña junto al AST original ───
        self.tree_panel.setWindowTitle("AST original")
        self.sem_panel = AnnotatedTreePanel(self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.sem_panel)
        self.tabifyDockWidget(self.tree_panel, self.sem_panel)
        self.setTabPosition(Qt.DockWidgetArea.RightDockWidgetArea,
                            QTabWidget.TabPosition.North)
        self.sem_panel.hide()    # oculto hasta el primer análisis semántico

        # ── Panel derecho (código de tres direcciones) ────────────────────────
        # Solo se muestra al ejecutar la fase intermedia; ocupa el lugar de los
        # árboles. Las demás fases lo ocultan y vuelven a mostrar los árboles.
        self.ci_panel = QDockWidget("Código intermedio de tres direcciones", self)
        self.ci_panel.setObjectName("ci_panel")
        self.ci_panel_output = self.output_panel._create_console()
        self.ci_panel.setWidget(self.ci_panel_output)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.ci_panel)
        self.ci_panel.hide()

        # ── Ejecución en la TM ────────────────────────────────────────────────
        self.tm = None
        self._run_id = 0
        self.output_panel.entrada_edit.returnPressed.connect(self._enviar_entrada)
        self.output_panel.entrada_btn.clicked.connect(self._enviar_entrada)
        self.output_panel.detener_btn.clicked.connect(lambda: self._detener_tm())

        # ── Status bar ────────────────────────────────────────────────────────
        self.cursor_label = QLabel("Ln 1, Col 1")
        self.statusBar().addPermanentWidget(self.cursor_label)
        self.statusBar().showMessage("Listo")

        # ── Menú y barra de herramientas ──────────────────────────────────────
        menu_bar, tool_bar = create_top_bar(self)
        create_menu_bar(self, menu_bar)
        create_toolbar(self, tool_bar)

    # ── Status bar ────────────────────────────────────────────────────────────

    def update_cursor_position(self, line: int, col: int):
        self.cursor_label.setText(f"Ln {line}, Col {col}")

    # ── Gestión de archivos ───────────────────────────────────────────────────

    @property
    def current_file(self) -> str | None:
        """Ruta del archivo de la pestaña activa."""
        editor = self.tabeditor.current_editor()
        return editor.file_path if editor else None

    @current_file.setter
    def current_file(self, ruta: str | None):
        editor = self.tabeditor.current_editor()
        if editor:
            editor.file_path = ruta

    def new_file(self):
        self.tabeditor.add_tab("Nuevo.txt")
        self.current_file = None
        self.statusBar().showMessage("Nuevo archivo creado")

    def open_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Abrir archivo", "",
            "Archivos de código (*.txt *.py *.c *.h *.cpp *.java);;Todos (*.*)"
        )
        if not file_path:
            return

        filename = file_path.split("/")[-1]
        self.tabeditor.add_tab(filename)

        editor = self.tabeditor.current_editor()
        if editor:
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    editor.setPlainText(f.read())
                editor.cursorPositionInfo.connect(self.update_cursor_position)
            except Exception as e:
                QMessageBox.critical(self, "Error", f"No se pudo abrir el archivo:\n{e}")
                return

        self.current_file = file_path
        self.statusBar().showMessage(f"Abierto: {filename}")

    def save_file(self):
        editor = self.tabeditor.current_editor()
        if not editor:
            return

        if not self.current_file:
            self.save_file_as()
            return

        try:
            with open(self.current_file, "w", encoding="utf-8") as f:
                f.write(editor.toPlainText())
            self.statusBar().showMessage(f"Guardado: {self.current_file.split('/')[-1]}")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"No se pudo guardar:\n{e}")

    def save_file_as(self):
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Guardar como", "",
            "Archivos de código (*.txt *.py *.c *.h *.cpp *.java);;Todos (*.*)"
        )
        if not file_path:
            return

        self.current_file = file_path
        self.tabeditor.set_tab_title(file_path.split("/")[-1])
        self.save_file()

    def close_file(self):
        self.tabeditor.close_tab(self.tabeditor.tabs.currentIndex())

    def _show_output(self, tab_index):
        self.output_panel.show()
        self.output_panel.raise_()
        self.output_panel.tabs.setCurrentIndex(tab_index)

    # COMPILER (usa output_panel)
    def run_lexico(self):
        import traceback
        try:
            editor = self.tabeditor.current_editor()
            if not editor:
                self.output_panel.lexico_output.setPlainText("No hay ningún archivo abierto.")
                self._show_output(0)
                return

            source = editor.toPlainText()
            tokens = tokenize_with_positions(source)

            if not tokens:
                self.output_panel.lexico_output.setPlainText("(sin tokens)")
                self._show_output(0)
                return

            lines = []
            errors = []
            for tipo, valor, start, _end in tokens:
                line_no = source.count('\n', 0, start) + 1
                if tipo == 'ERROR':
                    last_nl = source.rfind('\n', 0, start)
                    col_no = start - last_nl if last_nl != -1 else start + 1
                    errors.append(
                        f"Línea {line_no}, columna {col_no}: "
                        f"token no reconocido «{valor}»"
                    )
                    continue
                if tipo == 'COMMENT':
                    continue
                if tipo == 'OPERATOR':
                    categoria = operator_category(valor)
                else:
                    categoria = TIPO_ES.get(tipo, tipo)
                lines.append(f"Línea {line_no:<3d}  {categoria:20s}  {valor}")

            self.output_panel.lexico_output.setPlainText("\n".join(lines))

            if errors:
                self.output_panel.errores_output.setPlainText("\n".join(errors))
            else:
                self.output_panel.errores_output.setPlainText("Sin errores léxicos.")

            self._show_output(0)

        except Exception:
            self.output_panel.lexico_output.setPlainText(traceback.format_exc())
            self._show_output(0)

    def run_sintactico(self):
        import traceback
        panel = self.output_panel
        try:
            editor = self.tabeditor.current_editor()
            if not editor:
                panel.sintactico_output.setPlainText("No hay ningún archivo abierto.")
                self._show_output(1)
                return

            source = editor.toPlainText()
            tokens = tokenize_with_lines(source)

            # ── 1) Errores léxicos: deben eliminarse antes de validar sintaxis ─
            lexicos = [
                f"Léxico — Línea {ln}, columna {col}: token no reconocido «{val}»"
                for tipo, val, ln, col in tokens if tipo == 'ERROR'
            ]
            # Stream para el parser: sin comentarios ni tokens de error.
            stream = [t for t in tokens if t[0] not in ('COMMENT', 'ERROR')]

            # ── 2) Análisis sintáctico ────────────────────────────────────────
            ast, sintacticos = parse_tokens(stream)

            # ── 3) Salida en consola Sintáctico ──────────────────────────────
            panel.sintactico_output.clear()
            panel.write(panel.sintactico_output, "▶ Análisis Sintáctico", "info")
            if lexicos:
                panel.write(panel.sintactico_output,
                            f"⚠ {len(lexicos)} error(es) léxico(s): corrígelos para una validación completa.",
                            "warning")
            self._print_ast(ast, panel.sintactico_output)

            # ── 4) Consola Errores ───────────────────────────────────────────
            err_lines = list(lexicos)
            err_lines += [
                f"Sintáctico — Línea {ln}, columna {col}: {msg}"
                for msg, ln, col in sintacticos
            ]
            if err_lines:
                panel.errores_output.setPlainText("\n".join(err_lines))
            else:
                panel.errores_output.setPlainText("Sin errores léxicos ni sintácticos.")

            if sintacticos:
                panel.write(panel.sintactico_output,
                            f"✗ {len(sintacticos)} error(es) sintáctico(s). Ver pestaña Errores.",
                            "error")
            else:
                panel.write(panel.sintactico_output, "✓ Análisis sintáctico correcto.", "success")

            # ── 5) Subrayado rojo de errores en el editor ────────────────────
            markers = [
                (ln, col, f"léxico: token no reconocido «{val}»")
                for tipo, val, ln, col in tokens if tipo == 'ERROR'
            ]
            markers += [(ln, col, msg) for msg, ln, col in sintacticos]
            editor.set_error_markers(markers)

            # ── 6) Panel derecho del árbol (gráfico, colapsable, auto-expandido) ─
            self.tree_panel.set_ast(ast, errores=sintacticos)
            self.ci_panel.hide()
            self.tree_panel.show()
            self.tree_panel.raise_()

            self._show_output(1)

        except Exception:
            panel.sintactico_output.setPlainText(traceback.format_exc())
            self._show_output(1)

    def _print_ast(self, node, console, depth=0):
        """Vuelca el AST en texto indentado en la consola (respaldo del árbol gráfico)."""
        if node is None:
            return
        prefix = "  " * depth
        suffix = f"  (L{node.line}, C{node.col})" if node.line is not None else ""
        self.output_panel.write(console, f"{prefix}{node.label()}{suffix}", "dim" if depth else "accent")
        for child in node.children:
            self._print_ast(child, console, depth + 1)

    def run_semantico(self):
        import traceback
        panel = self.output_panel
        consola = panel.semantico_output
        try:
            editor = self.tabeditor.current_editor()
            if not editor:
                consola.setPlainText("No hay ningún archivo abierto.")
                self._show_output(2)
                return

            # ── 1) Fases previas: léxico y sintáctico ────────────────────────
            source = editor.toPlainText()
            tokens = tokenize_with_lines(source)
            lexicos = [
                (f"token no reconocido «{val}»", ln, col)
                for tipo, val, ln, col in tokens if tipo == 'ERROR'
            ]
            stream = [t for t in tokens if t[0] not in ('COMMENT', 'ERROR')]
            ast, sintacticos = parse_tokens(stream)

            # ── 2) Análisis semántico sobre una copia del AST ────────────────
            resultado = analizar(ast)
            semanticos = resultado.errores

            # ── 3) Consola Semántico: árbol anotado + recorrido ──────────────
            consola.clear()
            panel.write(consola, "▶ Análisis Semántico", "info")
            if lexicos or sintacticos:
                panel.write(
                    consola,
                    f"⚠ Hay {len(lexicos)} error(es) léxico(s) y {len(sintacticos)} "
                    f"sintáctico(s): el análisis semántico puede ser incompleto.",
                    "warning")

            panel.write(consola, "", "text")
            panel.write(consola, "── Árbol con anotaciones semánticas ──", "accent")
            panel.write(consola, "   ↑ sintetizado   ↓ heredado", "dim")
            for texto, con_error in volcar_arbol(resultado.arbol):
                panel.write(consola, texto, "error" if con_error else "text")

            panel.write(consola, "", "text")
            panel.write(consola, "── Recorrido semántico ──", "accent")
            for linea, texto in resultado.bitacora:
                prefijo = f"L{linea:<3d} " if linea is not None else "     "
                panel.write(consola, prefijo + texto,
                            "error" if texto.startswith("✗") else "dim")

            panel.write(consola, "", "text")
            if semanticos:
                panel.write(consola,
                            f"✗ {len(semanticos)} error(es) semántico(s). Ver pestaña Errores.",
                            "error")
            else:
                panel.write(consola, "✓ Análisis semántico correcto.", "success")

            # ── 4) Pestaña Tabla de Símbolos (tabla real con columnas) ───────
            panel.set_symbol_table(resultado.tabla.filas())
            panel.write(consola, "", "text")
            panel.write(consola, "── Tabla de símbolos ──", "accent")
            for linea in resultado.tabla.formatear().splitlines():
                panel.write(consola, linea, "text")

            # ── 5) Pestaña Errores (lista separada por fase) ─────────────────
            err_lines = formatear_errores(lexicos, 'LÉXICO')
            err_lines += formatear_errores(sintacticos, 'SINTÁCTICO')
            err_lines += formatear_errores(semanticos, 'SEMÁNTICO')
            panel.errores_output.setPlainText(
                "\n".join(err_lines) if err_lines
                else "Sin errores léxicos, sintácticos ni semánticos.")

            # ── 6) Subrayado de errores en el editor ─────────────────────────
            markers = [(ln, col, f"léxico: {msg}") for msg, ln, col in lexicos]
            markers += [(ln, col, msg) for msg, ln, col in sintacticos]
            markers += [(ln, col, f"semántico: {msg}") for msg, ln, col in semanticos]
            editor.set_error_markers(markers)

            # ── 7) Paneles: AST original arriba, AST anotado abajo ───────────
            self.tree_panel.set_ast(ast, errores=sintacticos)
            self.sem_panel.set_arbol(resultado.arbol, errores=semanticos)
            self.ci_panel.hide()
            self.tree_panel.show()
            self.sem_panel.show()
            self.sem_panel.raise_()
            self.resizeDocks([self.sem_panel], [560], Qt.Orientation.Horizontal)

            self._show_output(2)

        except Exception:
            consola.setPlainText(traceback.format_exc())
            self._show_output(2)

    # ── Generación de código TM ───────────────────────────────────────────────

    def _show_widget(self, widget):
        self.output_panel.show()
        self.output_panel.raise_()
        self.output_panel.tabs.setCurrentWidget(widget)

    def _ruta_fuente(self):
        """Ruta del programa de la pestaña actual. Si no está guardado, la
        salida va a la carpeta «salida» del proyecto (ruta relativa al IDE)."""
        titulo = self.tabeditor.tabs.tabText(self.tabeditor.tabs.currentIndex()) or "Nuevo.txt"
        if self.current_file and os.path.basename(self.current_file) == titulo:
            return self.current_file
        carpeta = os.path.join(PROYECTO, "salida")
        os.makedirs(carpeta, exist_ok=True)
        return os.path.join(carpeta, titulo)

    def _compilar_actual(self, mostrar_arboles=True):
        """Compila el texto ACTUAL del editor (todas las fases). Actualiza
        árboles, tabla de símbolos, errores y las vistas de código.
        Devuelve (resultado, ruta_tm) o (None, None) si no hay editor."""
        panel = self.output_panel
        editor = self.tabeditor.current_editor()
        if not editor:
            return None, None
        ruta = self._ruta_fuente()
        r = compilar(editor.toPlainText(), os.path.basename(ruta))

        # Errores de todas las fases y subrayado en el editor
        err_lines = r.errores_formateados()
        panel.errores_output.setPlainText(
            "\n".join(err_lines) if err_lines
            else "Sin errores léxicos, sintácticos ni semánticos.")
        markers = [(ln, col, f"léxico: {msg}") for msg, ln, col in r.lexicos]
        markers += [(ln, col, msg) for msg, ln, col in r.sintacticos]
        markers += [(ln, col, f"semántico: {msg}") for msg, ln, col in r.semanticos]
        editor.set_error_markers(markers)

        # Árbol validado y tabla de símbolos del programa recién compilado
        panel.set_symbol_table(r.semantico.tabla.filas())
        self.tree_panel.set_ast(r.ast, errores=r.sintacticos)
        self.sem_panel.set_arbol(r.semantico.arbol, errores=r.semanticos)
        if mostrar_arboles:
            self.ci_panel.hide()
            self.tree_panel.show()
            self.sem_panel.show()

        consolas_ci = (panel.tres_direcciones_output, self.ci_panel_output)
        for ci in consolas_ci:
            ci.clear()
        if not r.ok:
            n = len(err_lines)
            panel.clear_tm_code(f"✗ No se generó código TM: {n} error(es) en el análisis. "
                                f"Ver pestaña Errores.")
            for ci in consolas_ci:
                panel.write(ci, f"✗ No se generó código: {n} error(es). Ver pestaña Errores.",
                            "error")
            self.statusBar().showMessage("Compilación con errores: no se generó código")
            return r, None

        ruta_tm, ruta_ci = rutas_salida(ruta)
        with open(ruta_tm, "w", encoding="utf-8") as f:
            f.write(r.codigo_tm)
        with open(ruta_ci, "w", encoding="utf-8") as f:
            f.write(r.codigo_ci)

        instrucciones = r.emisor.instrucciones()
        panel.set_tm_code(
            instrucciones,
            f"✓ {os.path.basename(ruta_tm)} · {len(instrucciones)} instrucciones TM · "
            f"árbol validado sin errores · {ruta_tm}")
        for ci in consolas_ci:
            panel.write(ci, f"Código intermedio de tres direcciones · {ruta_ci}", "info")
            panel.write(ci, "(salida didáctica: la TM ejecuta el archivo .tm, no este)", "dim")
            panel.write(ci, "", "text")
            for linea in r.codigo_ci.splitlines():
                if linea.startswith("#"):
                    panel.write(ci, linea, "dim")
                elif linea.endswith(":"):
                    panel.write(ci, linea, "warning")
                else:
                    panel.write(ci, linea, "text")
        self.statusBar().showMessage(f"Código TM generado: {ruta_tm}")
        return r, ruta_tm

    def run_intermedio(self):
        import traceback
        try:
            self._detener_tm(silencioso=True)
            r, _ = self._compilar_actual(mostrar_arboles=False)
            if r is None:
                self.output_panel.clear_tm_code("No hay ningún archivo abierto.")
            else:
                # En la fase intermedia el lado derecho muestra el .ci en vez
                # de los árboles (que siguen disponibles en las otras fases).
                self.tree_panel.hide()
                self.sem_panel.hide()
                self.ci_panel.show()
                self.ci_panel.raise_()
                self.resizeDocks([self.ci_panel], [420], Qt.Orientation.Horizontal)
            self._show_widget(self.output_panel.codigo_intermedio_output)
        except Exception:
            self.output_panel.clear_tm_code("Error interno al generar código (ver Errores).")
            self.output_panel.errores_output.setPlainText(traceback.format_exc())
            self._show_widget(self.output_panel.errores_output)

    # ── Ejecución en la máquina TM ────────────────────────────────────────────

    def run_ejecucion(self):
        """Compila el programa actual, carga el .tm generado en la TM y lo ejecuta."""
        import traceback
        panel = self.output_panel
        consola = panel.ejecucion_output
        try:
            self._detener_tm(silencioso=True)
            consola.clear()
            r, ruta_tm = self._compilar_actual()
            if r is None:
                panel.write(consola, "No hay ningún archivo abierto.", "error")
                self._show_widget(panel.ejecucion_tab)
                return
            if ruta_tm is None:
                panel.write(consola, "✗ El programa tiene errores: no se generó código TM "
                                     "y no se ejecuta nada. Ver pestaña Errores.", "error")
                self._show_widget(panel.ejecucion_tab)
                return

            with open(ruta_tm, encoding="utf-8") as f:
                texto_tm = f.read()
            try:
                self.tm = MaquinaTM(texto_tm, salida=self._salida_tm)
            except ErrorCarga as ex:
                panel.write(consola, f"✗ Error al cargar {ruta_tm}: {ex}", "error")
                self._show_widget(panel.ejecucion_tab)
                return

            panel.write(consola, f"▶ Simulador TM · {ruta_tm}", "info")
            panel.write(consola, "", "text")
            panel.detener_btn.setEnabled(True)
            self._run_id += 1
            self._show_widget(panel.ejecucion_tab)
            self._continuar_tm(self._run_id)
        except Exception:
            panel.write(consola, traceback.format_exc(), "error")
            self._show_widget(panel.ejecucion_tab)

    def _salida_tm(self, texto):
        self.output_panel.write(self.output_panel.ejecucion_output, texto, "success", end="")

    def _continuar_tm(self, run_id):
        if self.tm is None or run_id != self._run_id:
            return
        panel = self.output_panel
        estado = self.tm.ejecutar(PASOS_POR_TANDA)
        if estado == OK:
            if self.tm.pasos >= MAX_PASOS:
                panel.write(panel.ejecucion_output,
                            f"\n✗ Se detuvo tras {self.tm.pasos} instrucciones "
                            f"(¿ciclo infinito?).", "error")
                self._terminar_tm()
            else:
                QTimer.singleShot(0, lambda: self._continuar_tm(run_id))
            return
        if estado == ESPERA_ENTRADA:
            tipo = self.tm.tipo_entrada()
            panel.set_input_enabled(True, f"IN: ingrese un valor {tipo} ▸")
            self.statusBar().showMessage(f"La TM espera un valor {tipo} (instrucción "
                                         f"{'INF' if tipo == 'real' else 'IN'})")
            return
        ok = estado == 'HALT'
        panel.write(panel.ejecucion_output, "", "text")
        panel.write(panel.ejecucion_output,
                    f"{'✓' if ok else '✗'} {MENSAJES[estado]} · "
                    f"instrucciones ejecutadas: {self.tm.pasos}",
                    "info" if ok else "error")
        self._terminar_tm()

    def _enviar_entrada(self):
        if self.tm is None:
            return
        panel = self.output_panel
        texto = panel.entrada_edit.text()
        error = self.tm.dar_entrada(texto)
        if error:
            panel.write(panel.ejecucion_output, error, "error")
            panel.entrada_edit.selectAll()
            return
        panel.write(panel.ejecucion_output, f"⟵ {texto.strip()}", "warning")
        panel.entrada_edit.clear()
        panel.set_input_enabled(False, "")
        self._continuar_tm(self._run_id)

    def _terminar_tm(self):
        self.tm = None
        self.output_panel.set_input_enabled(False, "")
        self.output_panel.detener_btn.setEnabled(False)
        self.statusBar().showMessage("Ejecución terminada")

    def _detener_tm(self, silencioso=False):
        if self.tm is None:
            return
        self._run_id += 1
        if not silencioso:
            self.output_panel.write(self.output_panel.ejecucion_output,
                                    "\n■ Ejecución detenida por el usuario.", "warning")
        self._terminar_tm()

    # ── Sidebar ───────────────────────────────────────────────────────────────

    def open_file_from_sidebar(self, index):
        file_path = self.sidebar.model.filePath(index)
        if self.sidebar.model.isDir(index):
            return

        filename = file_path.split("/")[-1]
        self.tabeditor.add_tab(filename)

        editor = self.tabeditor.current_editor()
        if editor:
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    editor.setPlainText(f.read())
                editor.cursorPositionInfo.connect(self.update_cursor_position)
            except Exception as e:
                QMessageBox.critical(self, "Error", f"No se pudo abrir:\n{e}")
                return

        self.current_file = file_path
        self.statusBar().showMessage(f"Abierto: {filename}")