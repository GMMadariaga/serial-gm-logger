"""
GUI interface for Enhanced PuTTY
"""
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import threading
import sys
import queue
import serial
import serial.tools.list_ports
import re
from main import EnhancedPuTTY
from serial_improved import ImprovedSerialThread


class SSHThread(threading.Thread):
    """Thread para manejar la conexión SSH sin bloquear la GUI"""
    def __init__(self, app, hostname, username, password, port, terminal_queue):
        super().__init__()
        self.app = app
        self.hostname = hostname
        self.username = username
        self.password = password
        self.port = port
        self.terminal_queue = terminal_queue
        self.stop_event = threading.Event()

    def run(self):
        try:
            # Conectar usando la clase EnhancedPuTTY
            self.app.connect_ssh(self.hostname, self.username, self.password, self.port)

            # Mantener el hilo activo mientras haya conexión
            while not self.stop_event.is_set() and self.app.shell and self.app.shell.active:
                if self.app.shell.recv_ready():
                    data = self.app.shell.recv(1024).decode('utf-8')
                    if data:
                        self.terminal_queue.put(('output', data))

                # Pequeña pausa para no consumir CPU
                self.stop_event.wait(0.1)

        except Exception as e:
            self.terminal_queue.put(('error', str(e)))

    def stop(self):
        self.stop_event.set()
        if hasattr(self.app, 'disconnect'):
            self.app.disconnect()




class SerialGMGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Serial-GM - Terminal Serial y SSH")
        self.root.geometry("900x600")

        # Intentar cargar el ícono si existe
        try:
            self.root.iconbitmap("icon.ico")  # Ruta relativa al ícono en la raíz
        except tk.TclError:
            # Si no se puede cargar el ícono, continuar sin él
            pass

        # Initialize the backend
        self.app = EnhancedPuTTY()

        # Variables para los campos de entrada
        self.hostname_var = tk.StringVar()
        self.username_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.port_var = tk.IntVar(value=22)

        # Variables para la conexión SSH
        self.ssh_thread = None
        self.terminal_queue = queue.Queue()
        self.is_connected = False

        # Variables para la configuración del terminal
        self.terminal_font_size = tk.IntVar(value=self.app.config.get("terminal_settings", {}).get("font_size", 12))
        self.terminal_font_family = tk.StringVar(value=self.app.config.get("terminal_settings", {}).get("font_family", "Courier New"))
        self.terminal_theme = tk.StringVar(value=self.app.config.get("terminal_settings", {}).get("theme", "dark"))

        # Variables para la conexión serie
        self.serial_port_var = tk.StringVar(value="COM12")  # Puerto serie por defecto
        self.serial_baudrate_var = tk.IntVar(value=115200)  # Velocidad por defecto
        self.serial_thread = None

        # Variable para controlar la pausa de la visualización de datos
        self.data_paused = False

        # Buffer para almacenar datos recibidos durante la pausa
        self.data_buffer = []

        # Inicializar el estado del botón de pausa
        self.current_pause_state = "Pausar"  # Para controlar el texto del botón

        self.create_widgets()

        # Iniciar el procesamiento de la cola
        self.root.after(100, self.process_terminal_queue)

        # Vincular la tecla F11 para alternar pantalla completa
        self.root.bind('<F11>', lambda event: self.toggle_fullscreen())

        # Vincular evento de cierre de ventana para desconectar adecuadamente
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

        # Vincular tecla Escape para salir de pantalla completa
        self.root.bind('<Escape>', lambda event: self.exit_fullscreen())

    def create_sidebar(self, parent):
        """Crear el menú lateral compacto"""
        sidebar = ttk.Frame(parent, width=120, relief=tk.RAISED, borderwidth=2)
        sidebar.pack(side=tk.LEFT, fill=tk.Y, padx=(5, 0), pady=5)
        sidebar.pack_propagate(False)  # Mantener el ancho fijo

        # Botones del menú lateral
        buttons_info = [
            ("🔌", "Conexión", self.show_connection_menu),
            ("⏸️", "Acciones", self.show_control_menu),
            ("💾", "Guardadas", self.show_saved_connections_menu),
            ("📁", "Archivo", self.show_file_menu),
            ("👁️", "Ver", self.show_view_menu),
            ("⚙️", "Herram.", self.show_tools_menu),
            ("❓", "Ayuda", self.about_dialog),
        ]

        for i, (icon, text, command) in enumerate(buttons_info):
            btn = tk.Button(
                sidebar,
                text=f"{icon}\n{text}",
                command=command,
                font=("Arial", 8),
                width=12,
                height=3,
                relief=tk.RAISED,
                bd=1
            )
            btn.pack(pady=2, padx=2, fill=tk.X)

    def show_control_menu(self):
        """Mostrar menú de control como ventana emergente"""
        control_popup = tk.Menu(self.root, tearoff=0)

        # Añadir comandos al menú
        control_popup.add_command(label="Pausar/Reanudar", command=self.toggle_pause)
        control_popup.add_command(label="Desconectar", command=self.disconnect_all)
        control_popup.add_separator()
        control_popup.add_command(label="Limpiar Terminal", command=self.clear_terminal)

        try:
            control_popup.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        finally:
            control_popup.grab_release()

    def clear_terminal(self):
        """Limpiar el contenido del terminal"""
        self.terminal_text.delete(1.0, tk.END)

    def show_filter_dialog(self):
        """Mostrar diálogo de filtros"""
        filter_win = tk.Toplevel(self.root)
        filter_win.title("Filtros")
        filter_win.geometry("400x300")
        filter_win.transient(self.root)
        filter_win.grab_set()

        # Variables para los filtros
        self.keyword_var = tk.StringVar()
        self.error_var = tk.BooleanVar(value=True)
        self.info_var = tk.BooleanVar(value=True)
        self.warn_var = tk.BooleanVar(value=True)

        # Campo de búsqueda
        ttk.Label(filter_win, text="Palabra clave (mínimo 3 caracteres):").pack(pady=5)
        keyword_entry = ttk.Entry(filter_win, textvariable=self.keyword_var, width=30)
        keyword_entry.pack(pady=5)

        # Checkboxes para tipos de mensajes
        ttk.Label(filter_win, text="Tipos de mensajes a mostrar:").pack(pady=(20, 5))

        checkbox_frame = ttk.Frame(filter_win)
        checkbox_frame.pack(pady=5)

        ttk.Checkbutton(checkbox_frame, text="Errores (E)", variable=self.error_var).pack(side=tk.LEFT, padx=10)
        ttk.Checkbutton(checkbox_frame, text="Información (I)", variable=self.info_var).pack(side=tk.LEFT, padx=10)
        ttk.Checkbutton(checkbox_frame, text="Advertencias (W)", variable=self.warn_var).pack(side=tk.LEFT, padx=10)

        # Botones de acción
        button_frame = ttk.Frame(filter_win)
        button_frame.pack(pady=20)

        ttk.Button(button_frame, text="Aplicar", command=lambda: [self.apply_filters(), filter_win.destroy()]).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Limpiar", command=self.clear_filters).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Exportar HTML", command=lambda: [self.export_to_html(), filter_win.destroy()]).pack(side=tk.LEFT, padx=5)

    def apply_filters(self):
        """Aplicar los filtros seleccionados"""
        # Aquí se aplicarían los filtros a la visualización
        # Por ahora, solo mostraremos un mensaje
        keyword = self.keyword_var.get()
        show_errors = self.error_var.get()
        show_info = self.info_var.get()
        show_warns = self.warn_var.get()

        # Actualizar el botón de filtro para mostrar estado
        active_filters = []
        if keyword:
            active_filters.append(f"Texto:'{keyword}'")
        if not show_errors:
            active_filters.append("Sin E")
        if not show_info:
            active_filters.append("Sin I")
        if not show_warns:
            active_filters.append("Sin W")

        if active_filters:
            self.filter_button.config(text=f"🔍 Filtrando ({', '.join(active_filters)})")
        else:
            self.filter_button.config(text="🔍 Filtrar")

    def clear_filters(self):
        """Limpiar todos los filtros"""
        self.keyword_var.set("")
        self.error_var.set(True)
        self.info_var.set(True)
        self.warn_var.set(True)
        self.filter_button.config(text="🔍 Filtrar")

    def export_to_html(self):
        """Exportar el contenido filtrado a HTML con formato de colores"""
        from tkinter import filedialog
        import os
        import re
        from datetime import datetime

        # Pedir al usuario que seleccione la ubicación y nombre del archivo
        default_filename = f"terminal_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
        default_path = os.path.join(os.getcwd(), "backup", default_filename)

        file_path = filedialog.asksaveasfilename(
            defaultextension=".html",
            filetypes=[("HTML files", "*.html"), ("All files", "*.*")],
            title="Guardar log como HTML",
            initialfile=default_filename,
            initialdir=os.path.join(os.getcwd(), "backup")
        )

        if file_path:
            try:
                # Obtener todo el contenido del terminal
                content = self.terminal_text.get(1.0, tk.END)

                # Generar HTML con formato
                html_content = self.generate_html_report(content)

                # Escribir en el archivo
                with open(file_path, 'w', encoding='utf-8') as file:
                    file.write(html_content)

                messagebox.showinfo("Éxito", f"Log exportado correctamente a:\n{file_path}")
            except Exception as e:
                messagebox.showerror("Error", f"No se pudo exportar el log:\n{str(e)}")

    def generate_html_report(self, content):
        """Generar reporte HTML con formato de colores"""
        import re
        from datetime import datetime

        # Cabecera HTML
        html = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>Reporte de Terminal - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</title>
    <style>
        body {{
            font-family: 'Courier New', monospace;
            background-color: #000;
            color: #00FF00;
            margin: 20px;
        }}
        .container {{
            max-width: 100%;
            overflow-x: auto;
        }}
        .line {{
            white-space: pre-wrap;
            line-height: 1.4;
        }}
        .info {{ color: #0000FF; }} /* Azul para info */
        .warning {{ color: #FFA500; }} /* Naranja para warning */
        .error {{ color: #FF0000; }} /* Rojo para error */
        .debug {{ color: #808080; }} /* Gris para debug */
        .time {{ color: #00FF00; }} /* Verde para timestamps */
        .xml {{ color: #800080; }} /* Púrpura para XML */
        .ansi-green {{ color: #00FF00; }}
        .ansi-red {{ color: #FF0000; }}
        .ansi-yellow {{ color: #FFFF00; }}
        .ansi-blue {{ color: #0000FF; }}
        .ansi-magenta {{ color: #FF00FF; }}
        .ansi-cyan {{ color: #00FFFF; }}
        .ansi-white {{ color: #FFFFFF; }}
        .ansi-black {{ color: #000000; }}
        .filtered-keyword {{
            background-color: yellow;
            color: black;
            font-weight: bold;
        }}
    </style>
</head>
<body>
    <h1>Reporte de Terminal</h1>
    <p>Generado el: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
    <div class="container">
"""

        # Dividir el contenido en líneas
        lines = content.split('\n')

        for line in lines:
            if line.strip():  # Solo procesar líneas no vacías
                # Detectar tipos de mensajes y aplicar clases CSS
                line_html = self.format_line_for_html(line)
                html += f'        <div class="line">{line_html}</div>\n'
            else:
                html += '        <div class="line"><br></div>\n'

        # Pie de página HTML
        html += """    </div>
</body>
</html>"""

        return html

    def format_line_for_html(self, line):
        """Formatear una línea para HTML con colores apropiados"""
        import re

        # Escapar caracteres HTML
        line = line.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

        # Patrones para diferentes tipos de mensajes
        # Ejemplo: "I (12345) MODULO: 2026/01/28 08:33:26 Mensaje"
        pattern = r'^([IWED])\s*\((\d+)\)\s+([^:]+):\s+(\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})\s+(.*)'

        match = re.match(pattern, line)
        if match:
            level_char = match.group(1)  # I, W, E o D
            time_id = match.group(2)     # ID de tiempo
            module = match.group(3)      # Módulo
            timestamp = match.group(4)   # Timestamp
            message = match.group(5)     # Mensaje

            # Determinar la clase según el nivel
            level_class = level_char.lower()
            if level_char == 'I':
                level_class = 'info'
            elif level_char == 'W':
                level_class = 'warning'
            elif level_char == 'E':
                level_class = 'error'
            elif level_char == 'D':
                level_class = 'debug'

            # Formatear la línea con clases CSS
            formatted_line = (
                f'<span class="{level_class}">{level_char}</span> '
                f'<span class="{level_class}">({time_id})</span> '
                f'<span class="module">{module}:</span> '
                f'<span class="time">{timestamp}</span> '
                f'<span class="message">{message}</span>'
            )

            return formatted_line
        else:
            # Si no coincide con el patrón estándar, revisar por códigos ANSI o palabras clave
            # Buscar códigos ANSI y reemplazarlos con spans
            ansi_pattern = re.compile(r'\[([A-Z]+)\]')
            parts = ansi_pattern.split(line)

            formatted_parts = []
            for part in parts:
                if part in ['RESET', 'BOLD', 'DIM', 'UNDERLINE', 'BLINK', 'REVERSE', 'BLACK', 'RED', 'GREEN', 'YELLOW', 'BLUE', 'MAGENTA', 'CYAN', 'WHITE']:
                    # Saltar códigos de formato
                    continue
                elif part.upper() in ['I', 'W', 'E', 'D'] and len(part) == 1:
                    # Detectar niveles de mensaje individuales
                    level_class = part.lower()
                    if part == 'I':
                        level_class = 'info'
                    elif part == 'W':
                        level_class = 'warning'
                    elif part == 'E':
                        level_class = 'error'
                    elif part == 'D':
                        level_class = 'debug'
                    formatted_parts.append(f'<span class="{level_class}">{part}</span>')
                else:
                    # Verificar si contiene palabras clave para resaltar
                    keyword = getattr(self, 'keyword_var', tk.StringVar()).get()
                    if keyword and len(keyword) >= 3 and keyword.lower() in part.lower():
                        # Resaltar la palabra clave
                        part = re.sub(f'({re.escape(keyword)})', r'<span class="filtered-keyword">\1</span>', part, flags=re.IGNORECASE)
                    formatted_parts.append(part)

            return ''.join(formatted_parts)

    def show_connection_menu(self):
        """Mostrar menú de conexión como ventana emergente"""
        connection_win = tk.Toplevel(self.root)
        connection_win.title("Configuración de Conexión")
        connection_win.geometry("400x300")
        connection_win.transient(self.root)
        connection_win.grab_set()

        # Notebook para pestañas de conexión
        notebook = ttk.Notebook(connection_win)
        notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # Pestaña SSH
        ssh_frame = ttk.Frame(notebook)
        notebook.add(ssh_frame, text="SSH")

        ttk.Label(ssh_frame, text="Host:").grid(row=0, column=0, sticky=tk.W, padx=5, pady=5)
        ttk.Entry(ssh_frame, textvariable=self.hostname_var).grid(row=0, column=1, padx=5, pady=5)

        ttk.Label(ssh_frame, text="Usuario:").grid(row=1, column=0, sticky=tk.W, padx=5, pady=5)
        ttk.Entry(ssh_frame, textvariable=self.username_var).grid(row=1, column=1, padx=5, pady=5)

        ttk.Label(ssh_frame, text="Contraseña:").grid(row=2, column=0, sticky=tk.W, padx=5, pady=5)
        ttk.Entry(ssh_frame, textvariable=self.password_var, show="*").grid(row=2, column=1, padx=5, pady=5)

        ttk.Label(ssh_frame, text="Puerto:").grid(row=3, column=0, sticky=tk.W, padx=5, pady=5)
        ttk.Entry(ssh_frame, textvariable=self.port_var).grid(row=3, column=1, padx=5, pady=5)

        # Botones de conexión SSH
        ssh_btn_frame = ttk.Frame(ssh_frame)
        ssh_btn_frame.grid(row=4, column=0, columnspan=2, pady=10)
        ttk.Button(ssh_btn_frame, text="Conectar SSH", command=lambda: [connection_win.destroy(), self.connect_ssh()]).pack(side=tk.LEFT, padx=5)
        ttk.Button(ssh_btn_frame, text="Desconectar", command=lambda: [connection_win.destroy(), self.disconnect_all()]).pack(side=tk.LEFT, padx=5)

        # Pestaña Serie
        serial_frame = ttk.Frame(notebook)
        notebook.add(serial_frame, text="Serie")

        ttk.Label(serial_frame, text="Puerto:").grid(row=0, column=0, sticky=tk.W, padx=5, pady=5)
        ports = [port.device for port in serial.tools.list_ports.comports()]
        if "COM12" not in ports and ports:
            self.serial_port_var.set(ports[0])
        elif "COM12" in ports:
            self.serial_port_var.set("COM12")
        ttk.Combobox(serial_frame, textvariable=self.serial_port_var, values=ports, width=15).grid(row=0, column=1, padx=5, pady=5)

        ttk.Label(serial_frame, text="Baudios:").grid(row=1, column=0, sticky=tk.W, padx=5, pady=5)
        ttk.Combobox(
            serial_frame,
            textvariable=self.serial_baudrate_var,
            values=[300, 1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200],
            width=10
        ).grid(row=1, column=1, padx=5, pady=5)

        # Botones de conexión serie
        serial_btn_frame = ttk.Frame(serial_frame)
        serial_btn_frame.grid(row=2, column=0, columnspan=2, pady=10)
        ttk.Button(serial_btn_frame, text="Conectar Serie", command=lambda: [connection_win.destroy(), self.connect_serial()]).pack(side=tk.LEFT, padx=5)
        ttk.Button(serial_btn_frame, text="Desconectar", command=lambda: [connection_win.destroy(), self.disconnect_all()]).pack(side=tk.LEFT, padx=5)

        # Botón de pausa/reanudación
        ttk.Button(serial_frame, text="Pausar/Reanudar", command=self.toggle_pause).grid(row=3, column=0, columnspan=2, pady=5)

    def show_saved_connections_menu(self):
        """Mostrar menú de conexiones guardadas como ventana emergente"""
        saved_win = tk.Toplevel(self.root)
        saved_win.title("Conexiones Guardadas")
        saved_win.geometry("500x300")
        saved_win.transient(self.root)
        saved_win.grab_set()

        # Frame para botones
        btn_frame = ttk.Frame(saved_win)
        btn_frame.pack(pady=10)

        ttk.Button(btn_frame, text="Cargar", command=self.load_connections).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Agregar", command=self.add_connection_dialog).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Eliminar", command=self.delete_connection).pack(side=tk.LEFT, padx=5)

        # Lista de conexiones
        connections_listbox = tk.Listbox(saved_win)
        connections_listbox.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # Cargar conexiones en la lista
        for conn in self.app.config.get("connections", []):
            display_text = f"{conn['name']} - {conn['hostname']}:{conn['port']} ({conn['username']})"
            connections_listbox.insert(tk.END, display_text)

        # Doble click para conectar
        def connect_from_list(event):
            selection = connections_listbox.curselection()
            if not selection:
                return

            index = selection[0]
            conn = self.app.config["connections"][index]

            # Cargar datos en los campos
            self.hostname_var.set(conn["hostname"])
            self.username_var.set(conn["username"])
            self.port_var.set(conn["port"])

            # Conectar
            self.connect_ssh()
            saved_win.destroy()

        connections_listbox.bind('<Double-Button-1>', connect_from_list)

    def show_file_menu(self):
        """Mostrar menú de archivo como ventana emergente"""
        file_popup = tk.Menu(self.root, tearoff=0)
        file_popup.add_command(label="Nueva conexión", command=self.add_connection_dialog)
        file_popup.add_command(label="Guardar configuración", command=self.save_config)
        file_popup.add_command(label="Guardar backup", command=self.save_backup)
        file_popup.add_separator()
        file_popup.add_command(label="Salir", command=self.root.quit)

        try:
            file_popup.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        finally:
            file_popup.grab_release()

    def show_view_menu(self):
        """Mostrar menú de vista como ventana emergente"""
        view_popup = tk.Menu(self.root, tearoff=0)
        view_popup.add_command(label="Pantalla Completa", command=self.toggle_fullscreen)
        view_popup.add_command(label="Salir de Pantalla Completa", command=self.exit_fullscreen)
        view_popup.add_separator()
        view_popup.add_command(label="Logs en Pantalla Completa", command=self.toggle_logs_fullscreen)

        try:
            view_popup.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        finally:
            view_popup.grab_release()

    def show_tools_menu(self):
        """Mostrar menú de herramientas como ventana emergente"""
        tools_popup = tk.Menu(self.root, tearoff=0)
        tools_popup.add_command(label="Gestionar conexiones", command=self.manage_connections)
        tools_popup.add_command(label="Configuración de terminal", command=self.terminal_settings)

        try:
            tools_popup.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        finally:
            tools_popup.grab_release()

    def create_widgets(self):
        # Crear el menú
        self.create_menu()

        # Crear el contenedor principal
        main_container = ttk.Frame(self.root)
        main_container.pack(fill=tk.BOTH, expand=True)

        # Crear el menú lateral
        self.create_sidebar(main_container)

        # Crear el panel principal de contenido (solo para terminal/logs)
        self.main_content_frame = ttk.Frame(main_container)
        self.main_content_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=5, pady=5)

        # Configurar el grid para que se expanda
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        self.main_content_frame.columnconfigure(0, weight=1)
        self.main_content_frame.rowconfigure(0, weight=1)

        # Panel principal único para terminal/logs
        main_panel = ttk.Frame(self.main_content_frame)
        main_panel.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), padx=5, pady=5)
        main_panel.columnconfigure(0, weight=1)
        main_panel.rowconfigure(0, weight=0)  # Toolbar
        main_panel.rowconfigure(1, weight=1)  # Terminal

        # Barra de herramientas para controles rápidos
        toolbar = ttk.Frame(main_panel)
        toolbar.grid(row=0, column=0, sticky=(tk.W, tk.E), pady=(0, 5))

        # Botones de control rápido
        self.pause_button = tk.Button(toolbar, text="⏸️ Pausar", command=self.toggle_pause, width=12)
        self.pause_button.pack(side=tk.LEFT, padx=2)

        self.disconnect_button = tk.Button(toolbar, text="⏹️ Desconectar", command=self.disconnect_all, width=12)
        self.disconnect_button.pack(side=tk.LEFT, padx=2)

        self.clear_button = tk.Button(toolbar, text="🗑️ Limpiar", command=self.clear_terminal, width=12)
        self.clear_button.pack(side=tk.LEFT, padx=2)

        # Botón de filtro
        self.filter_button = tk.Button(toolbar, text="🔍 Filtrar", command=self.show_filter_dialog, width=12)
        self.filter_button.pack(side=tk.LEFT, padx=2)

        # Botón de configuración de colores
        self.color_config_button = tk.Button(toolbar, text="🎨 Colores", command=self.show_color_config_dialog, width=12)
        self.color_config_button.pack(side=tk.LEFT, padx=2)

        # Panel principal para terminal/logs (único panel para ambos)
        terminal_frame = ttk.LabelFrame(main_panel, text="Terminal/Logs", padding="5")
        terminal_frame.grid(row=1, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        terminal_frame.columnconfigure(0, weight=1)
        terminal_frame.rowconfigure(0, weight=1)

        # Área de texto única para terminal y logs
        self.terminal_text = scrolledtext.ScrolledText(terminal_frame, wrap=tk.NONE)
        self.terminal_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))

        # Bind para capturar entrada del teclado y menú contextual de copiado
        self.terminal_text.bind('<KeyPress>', self.on_terminal_keypress)
        self.terminal_text.bind("<Button-3>", self.create_context_menu)  # Click derecho

        # Área de texto para logs (ahora es la misma que el terminal)
        self.logs_text = self.terminal_text

        # Variable para controlar el modo de pantalla completa de logs
        self.logs_fullscreen_mode = False
        self.original_main_frame_state = None

        # Cargar conexiones guardadas
        self.load_connections()

        # Aplicar la configuración inicial del terminal
        self.apply_terminal_settings()

        # Inicializar colores por defecto
        self.initialize_default_colors()

    def initialize_default_colors(self):
        """Inicializar los colores por defecto para los diferentes tipos de mensajes"""
        # Colores por defecto suaves a la vista
        self.color_config = {
            'info': '#4A90E2',      # Azul suave
            'warning': '#F5A623',   # Naranja suave
            'error': '#D0021B',     # Rojo oscuro (más suave que el rojo puro)
            'debug': '#7ED321',     # Verde suave
            'time': '#50E3C2',      # Turquesa suave
            'module': '#BD10E0',    # Morado suave
            'xml': '#9013FE',       # Púrpura suave
            'message': '#F8E71C',   # Amarillo suave
            'brackets': '#B8E986',  # Verde claro
            'ansi_green': '#7ED321',
            'ansi_red': '#D0021B',
            'ansi_yellow': '#F5A623',
            'ansi_blue': '#4A90E2',
            'ansi_magenta': '#BD10E0',
            'ansi_cyan': '#50E3C2',
            'ansi_white': '#FFFFFF',
            'ansi_black': '#000000'
        }

        # Configurar las etiquetas de color en el widget de texto
        self.configure_text_tags()

    def configure_text_tags(self):
        """Configurar las etiquetas de color en el widget de texto"""
        for tag, color in self.color_config.items():
            self.terminal_text.tag_configure(tag, foreground=color)

    def show_color_config_dialog(self):
        """Mostrar diálogo para configurar colores"""
        color_win = tk.Toplevel(self.root)
        color_win.title("Configuración de Colores")
        color_win.geometry("500x600")
        color_win.transient(self.root)
        color_win.grab_set()

        # Canvas con scrollbar para la configuración de colores
        canvas_frame = ttk.Frame(color_win)
        canvas_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        canvas = tk.Canvas(canvas_frame)
        scrollbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=canvas.yview)
        scrollable_frame = ttk.Frame(canvas)

        scrollable_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )

        canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        # Definir categorías de colores
        categories = {
            "Tipos de Mensajes": ["info", "warning", "error", "debug"],
            "Elementos de Tiempo": ["time"],
            "Módulos y Etiquetas": ["module", "xml", "brackets"],
            "Mensajes": ["message"],
            "Colores ANSI": ["ansi_green", "ansi_red", "ansi_yellow", "ansi_blue", "ansi_magenta", "ansi_cyan", "ansi_white", "ansi_black"]
        }

        row = 0
        for category, tags in categories.items():
            ttk.Label(scrollable_frame, text=category, font=("Arial", 12, "bold")).grid(row=row, column=0, columnspan=3, sticky="w", pady=(10, 5))
            row += 1

            for tag in tags:
                # Nombre del elemento
                ttk.Label(scrollable_frame, text=tag.replace('_', ' ').title()).grid(row=row, column=0, sticky="w", padx=(10, 5))

                # Botón para seleccionar color
                color_button = tk.Button(
                    scrollable_frame,
                    text="Color",
                    bg=self.color_config[tag],
                    command=lambda t=tag, btn=None: self.choose_color(t, btn)
                )
                color_button.grid(row=row, column=1, padx=(5, 5))

                # Referencia del botón para poder actualizarlo
                setattr(self, f'color_button_{tag}', color_button)

                # Mostrar valor hexadecimal actual
                hex_label = ttk.Label(scrollable_frame, text=self.color_config[tag])
                hex_label.grid(row=row, column=2, sticky="w", padx=(5, 0))
                setattr(self, f'hex_label_{tag}', hex_label)

                row += 1

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Botones de acción
        button_frame = ttk.Frame(color_win)
        button_frame.pack(pady=10)

        ttk.Button(button_frame, text="Aplicar", command=lambda: [self.apply_color_config(), color_win.destroy()]).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Restaurar", command=self.reset_to_default_colors).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Cerrar", command=color_win.destroy).pack(side=tk.LEFT, padx=5)

    def choose_color(self, tag, button):
        """Abrir selector de color para un tag específico"""
        from tkinter import colorchooser

        initial_color = self.color_config.get(tag, "#FFFFFF")
        color = colorchooser.askcolor(initialcolor=initial_color, title=f"Elegir color para {tag}")

        if color[1]:  # Si se seleccionó un color
            self.color_config[tag] = color[1]

            # Actualizar el botón y la etiqueta
            button_ref = getattr(self, f'color_button_{tag}', None)
            if button_ref:
                button_ref.config(bg=color[1])

            label_ref = getattr(self, f'hex_label_{tag}', None)
            if label_ref:
                label_ref.config(text=color[1])

    def apply_color_config(self):
        """Aplicar la configuración de colores"""
        self.configure_text_tags()
        # Aquí podrías guardar la configuración en el archivo de configuración si lo deseas

    def reset_to_default_colors(self):
        """Restaurar los colores por defecto"""
        self.initialize_default_colors()
        # Actualizar la interfaz de configuración de colores
        self.update_color_config_ui()

    def update_color_config_ui(self):
        """Actualizar la interfaz de configuración de colores"""
        # Esta función actualizaría los botones en la interfaz de configuración
        # con los valores actuales de color_config
        pass

    
    def process_terminal_queue(self):
        """Procesar la cola de mensajes del terminal"""
        # Procesar múltiples mensajes en un solo ciclo para mayor eficiencia
        messages_to_process = []

        try:
            # Recoger todos los mensajes disponibles en la cola
            while True:
                msg_type, content = self.terminal_queue.get_nowait()
                messages_to_process.append((msg_type, content))
        except queue.Empty:
            pass

        # Procesar todos los mensajes recolectados
        for msg_type, content in messages_to_process:
            if msg_type == 'output':
                if self.data_paused:
                    # Almacenar en buffer si está pausado
                    self.data_buffer.append(content)
                else:
                    # Insertar salida del servidor en el terminal con colores
                    self.insert_colored_output(content)
            elif msg_type == 'error':
                # Mostrar error
                wrapped_error = self.wrap_text(f"\nError: {content}\n")
                self.terminal_text.insert(tk.END, wrapped_error)
                self.terminal_text.see(tk.END)
                # Desconectar en caso de error
                self.disconnect_all()
                # No continuar procesando si hubo un error
                break

        # Programar la siguiente verificación (ajustar intervalo para mayor fluidez)
        # Solo si la ventana aún existe
        if self.root.winfo_exists():
            self.root.after(self.queue_update_interval, self.process_terminal_queue)

    def insert_colored_output(self, content):
        """Insertar salida con colores según el tipo de mensaje"""
        import re

        # Procesar secuencias ANSI en el contenido
        processed_content = self.process_ansi_codes(content)

        # Dividir el contenido en líneas para procesarlas individualmente
        lines = processed_content.split('\n')

        for i, line in enumerate(lines):
            if line.strip() or line.count('\n') > 0:  # Procesar líneas no vacías o con saltos
                # Buscar patrones de mensajes tipo ESP-IDF (I, W, E, D)
                # Ejemplo: "W (138763) SS_WST: 2026/01/28 08:33:26 Prc Regs Data 126: ..."
                pattern = r'^([IWED])\s*\((\d+)\)\s+([^:]+):\s+(\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})\s+(.*)'

                match = re.match(pattern, line)
                if match:
                    # Extraer partes del mensaje
                    level_char = match.group(1)      # "W"
                    time_id = match.group(2)         # "138763"
                    module = match.group(3)          # "SS_WST"
                    timestamp = match.group(4)       # "2026/01/28 08:33:26"
                    message = match.group(5)         # "Prc Regs Data 126: ..."

                    # Determinar el tag basado en la letra inicial
                    level_char_actual = match.group(1)  # Obtener el carácter real del mensaje
                    if level_char_actual == 'I':
                        level_tag = "info"
                    elif level_char_actual == 'W':
                        level_tag = "warning"
                    elif level_char_actual == 'E':
                        level_tag = "error"
                    elif level_char_actual == 'D':
                        level_tag = "debug"
                    else:
                        level_tag = "info"  # Por defecto

                    # Insertar cada parte con su color correspondiente
                    self.terminal_text.insert(tk.END, level_char, level_tag)
                    self.terminal_text.insert(tk.END, f" ({time_id}) ", level_tag)  # Espacio después del nivel
                    self.terminal_text.insert(tk.END, f"{module}: ", "module")  # Módulo en su color
                    self.terminal_text.insert(tk.END, timestamp, "time")  # Timestamp en su color
                    self.terminal_text.insert(tk.END, " ", "time")  # Espacio después del timestamp

                    # Procesar el mensaje para detectar XML y códigos ANSI
                    self.insert_formatted_message(message)
                else:
                    # Si no coincide con el patrón, insertar línea completa procesando códigos ANSI
                    self.insert_formatted_text(line)

            # Agregar salto de línea si no es la última línea
            if i < len(lines) - 1:
                self.terminal_text.insert(tk.END, '\n')

        # Limitar el número de líneas para mantener el rendimiento
        self.limit_terminal_lines()

        self.terminal_text.see(tk.END)

    def wrap_text(self, text, max_width=120):
        """Dividir texto largo en líneas más cortas"""
        if len(text) <= max_width:
            return text

        wrapped_lines = []
        current_line = ""

        # Dividir el texto en palabras
        words = text.split(' ')

        for word in words:
            # Si añadir la palabra excede el ancho máximo
            if len(current_line + word) > max_width:
                # Añadir la línea actual a las líneas envueltas
                if current_line:
                    wrapped_lines.append(current_line.strip())
                # Iniciar una nueva línea con la palabra actual
                current_line = word + " "
            else:
                # Añadir la palabra a la línea actual
                current_line += word + " "

        # Añadir la última línea si no está vacía
        if current_line:
            wrapped_lines.append(current_line.strip())

        return '\n'.join(wrapped_lines)

    def insert_formatted_message(self, message):
        """Insertar mensaje con formato especial para XML y códigos ANSI"""
        import re
        # Buscar si hay contenido XML en el mensaje
        xml_pattern = r'(<[^>]*>)'
        parts = re.split(xml_pattern, message)

        for part in parts:
            if part.startswith('<') and part.endswith('>'):
                # Es una etiqueta XML
                wrapped_part = self.wrap_text(part)
                self.terminal_text.insert(tk.END, wrapped_part, "xml")
            else:
                # Procesar posibles códigos ANSI en el texto
                self.insert_formatted_text(part)

    def insert_formatted_text(self, text):
        """Insertar texto aplicando formato basado en marcadores ANSI"""
        import re
        # Separar el texto por marcadores ANSI
        ansi_parts = re.split(r'(\[RESET\]|\[BOLD\]|\[DIM\]|\[UNDERLINE\]|\[BLINK\]|\[REVERSE\]|\[BLACK\]|\[RED\]|\[GREEN\]|\[YELLOW\]|\[BLUE\]|\[MAGENTA\]|\[CYAN\]|\[WHITE\]|\[BG_BLACK\]|\[BG_RED\]|\[BG_GREEN\]|\[BG_YELLOW\]|\[BG_BLUE\]|\[BG_MAGENTA\]|\[BG_CYAN\]|\[BG_WHITE\])', text)

        # Estado actual de formato
        current_format = None

        for part in ansi_parts:
            if part == '[RESET]':
                current_format = None
            elif part == '[BOLD]':
                current_format = "ansi_bold"
            elif part == '[DIM]':
                current_format = "ansi_dim"
            elif part == '[UNDERLINE]':
                current_format = "ansi_underline"
            elif part == '[BLINK]':
                current_format = "ansi_blink"
            elif part == '[REVERSE]':
                current_format = "ansi_reverse"
            elif part == '[BLACK]':
                current_format = "ansi_black"
            elif part == '[RED]':
                current_format = "ansi_red"
            elif part == '[GREEN]':
                current_format = "ansi_green"
            elif part == '[YELLOW]':
                current_format = "ansi_yellow"
            elif part == '[BLUE]':
                current_format = "ansi_blue"
            elif part == '[MAGENTA]':
                current_format = "ansi_magenta"
            elif part == '[CYAN]':
                current_format = "ansi_cyan"
            elif part == '[WHITE]':
                current_format = "ansi_white"
            elif part == '[BG_BLACK]':
                current_format = "ansi_black"  # Solo cambia el color del texto, no el fondo en esta implementación
            elif part == '[BG_RED]':
                current_format = "ansi_red"
            elif part == '[BG_GREEN]':
                current_format = "ansi_green"
            elif part == '[BG_YELLOW]':
                current_format = "ansi_yellow"
            elif part == '[BG_BLUE]':
                current_format = "ansi_blue"
            elif part == '[BG_MAGENTA]':
                current_format = "ansi_magenta"
            elif part == '[BG_CYAN]':
                current_format = "ansi_cyan"
            elif part == '[BG_WHITE]':
                current_format = "ansi_white"
            elif part != '':  # Si no es un marcador vacío
                # Aplicar ajuste de línea al texto
                wrapped_text = self.wrap_text(part)

                # Insertar el texto con el formato actual
                if current_format:
                    self.terminal_text.insert(tk.END, wrapped_text, current_format)
                else:
                    self.terminal_text.insert(tk.END, wrapped_text)

    def format_message_for_display(self, message):
        """Formatear mensaje para visualización, procesando XML y códigos ANSI"""
        # Buscar si hay contenido XML en el mensaje
        xml_pattern = r'(<[^>]*>)'
        parts = re.split(xml_pattern, message)

        formatted_message = ""
        for part in parts:
            if part.startswith('<') and part.endswith('>'):
                # Es una etiqueta XML - la dejamos como está por ahora
                formatted_message += part
            elif '[RESET]' in part or any(code in part for code in ['[BOLD]', '[DIM]', '[UNDERLINE]', '[BLINK]', '[REVERSE]', '[BLACK]', '[RED]', '[GREEN]', '[YELLOW]', '[BLUE]', '[MAGENTA]', '[CYAN]', '[WHITE]']):
                # Contiene códigos ANSI - procesarlos
                formatted_message += self.process_ansi_formatted_text(part)
            else:
                # Texto normal
                formatted_message += part

        return formatted_message

    def process_ansi_formatted_text(self, text):
        """Procesar texto que contiene marcadores ANSI"""
        # Para esta versión optimizada, simplemente eliminamos los marcadores
        # pero manteniendo el texto real
        import re
        ansi_marker_pattern = r'(\[RESET\]|\[BOLD\]|\[DIM\]|\[UNDERLINE\]|\[BLINK\]|\[REVERSE\]|\[BLACK\]|\[RED\]|\[GREEN\]|\[YELLOW\]|\[BLUE\]|\[MAGENTA\]|\[CYAN\]|\[WHITE\]|\[BG_BLACK\]|\[BG_RED\]|\[BG_GREEN\]|\[BG_YELLOW\]|\[BG_BLUE\]|\[BG_MAGENTA\]|\[BG_CYAN\]|\[BG_WHITE\])'
        clean_text = re.sub(ansi_marker_pattern, '', text)
        return clean_text

    def limit_terminal_lines(self):
        """Limitar el número de líneas en el terminal para mantener el rendimiento"""
        line_count = int(self.terminal_text.index('end-1c').split('.')[0])
        if line_count > self.max_terminal_lines:
            excess_lines = line_count - self.max_terminal_lines
            self.terminal_text.delete('1.0', f'{excess_lines}.0')

    def process_ansi_codes(self, text):
        """Procesar códigos ANSI para preparar el texto para coloreado"""
        import re

        # Patrón para detectar secuencias ANSI
        ansi_pattern = re.compile(r'\x1B\[(.*?)m')

        # Reemplazar secuencias ANSI con marcadores especiales
        # que serán procesados posteriormente para aplicar colores
        def replace_ansi(match):
            codes = match.group(1).split(';')
            if not codes or codes == ['']:
                return ''

            # Interpretar los códigos ANSI
            result = []
            for code in codes:
                if code == '0':
                    result.append('[RESET]')
                elif code == '1':
                    result.append('[BOLD]')
                elif code == '2':
                    result.append('[DIM]')
                elif code == '4':
                    result.append('[UNDERLINE]')
                elif code == '5':
                    result.append('[BLINK]')
                elif code == '7':
                    result.append('[REVERSE]')
                elif code == '30':
                    result.append('[BLACK]')
                elif code == '31':
                    result.append('[RED]')
                elif code == '32':
                    result.append('[GREEN]')
                elif code == '33':
                    result.append('[YELLOW]')
                elif code == '34':
                    result.append('[BLUE]')
                elif code == '35':
                    result.append('[MAGENTA]')
                elif code == '36':
                    result.append('[CYAN]')
                elif code == '37':
                    result.append('[WHITE]')
                elif code == '40':
                    result.append('[BG_BLACK]')
                elif code == '41':
                    result.append('[BG_RED]')
                elif code == '42':
                    result.append('[BG_GREEN]')
                elif code == '43':
                    result.append('[BG_YELLOW]')
                elif code == '44':
                    result.append('[BG_BLUE]')
                elif code == '45':
                    result.append('[BG_MAGENTA]')
                elif code == '46':
                    result.append('[BG_CYAN]')
                elif code == '47':
                    result.append('[BG_WHITE]')

            return ''.join(result)

        # Sustituir las secuencias ANSI con marcadores
        processed_text = ansi_pattern.sub(replace_ansi, text)
        return processed_text

    def insert_message_with_xml_colors(self, message):
        """Insertar mensaje con colores especiales para XML y códigos ANSI"""
        # Buscar si hay contenido XML en el mensaje
        xml_pattern = r'(<[^>]*>)'
        parts = re.split(xml_pattern, message)

        for part in parts:
            if part.startswith('<') and part.endswith('>'):
                # Es una etiqueta XML
                self.terminal_text.insert(tk.END, part, "xml")
            elif '[RESET]' in part:
                # Procesar marcadores ANSI
                self.insert_with_ansi_colors(part)
            else:
                # Es texto normal
                self.terminal_text.insert(tk.END, part)

    def insert_with_ansi_colors(self, text):
        """Insertar texto aplicando colores según marcadores ANSI"""
        # Separar el texto por marcadores ANSI
        ansi_parts = re.split(r'(\[RESET\]|\[BOLD\]|\[DIM\]|\[UNDERLINE\]|\[BLINK\]|\[REVERSE\]|\[BLACK\]|\[RED\]|\[GREEN\]|\[YELLOW\]|\[BLUE\]|\[MAGENTA\]|\[CYAN\]|\[WHITE\]|\[BG_BLACK\]|\[BG_RED\]|\[BG_GREEN\]|\[BG_YELLOW\]|\[BG_BLUE\]|\[BG_MAGENTA\]|\[BG_CYAN\]|\[BG_WHITE\])', text)

        for part in ansi_parts:
            if part == '[RESET]':
                self.terminal_text.insert(tk.END, "", "ansi_reset")
            elif part == '[BOLD]':
                self.terminal_text.insert(tk.END, "", "ansi_bold")
            elif part == '[DIM]':
                self.terminal_text.insert(tk.END, "", "ansi_dim")
            elif part == '[UNDERLINE]':
                self.terminal_text.insert(tk.END, "", "ansi_underline")
            elif part == '[BLINK]':
                self.terminal_text.insert(tk.END, "", "ansi_blink")
            elif part == '[REVERSE]':
                self.terminal_text.insert(tk.END, "", "ansi_reverse")
            elif part == '[BLACK]':
                self.terminal_text.insert(tk.END, "", "ansi_black")
            elif part == '[RED]':
                self.terminal_text.insert(tk.END, "", "ansi_red")
            elif part == '[GREEN]':
                self.terminal_text.insert(tk.END, "", "ansi_green")
            elif part == '[YELLOW]':
                self.terminal_text.insert(tk.END, "", "ansi_yellow")
            elif part == '[BLUE]':
                self.terminal_text.insert(tk.END, "", "ansi_blue")
            elif part == '[MAGENTA]':
                self.terminal_text.insert(tk.END, "", "ansi_magenta")
            elif part == '[CYAN]':
                self.terminal_text.insert(tk.END, "", "ansi_cyan")
            elif part == '[WHITE]':
                self.terminal_text.insert(tk.END, "", "ansi_white")
            elif part == '[BG_BLACK]':
                self.terminal_text.insert(tk.END, "", "ansi_black")
            elif part == '[BG_RED]':
                self.terminal_text.insert(tk.END, "", "ansi_red")
            elif part == '[BG_GREEN]':
                self.terminal_text.insert(tk.END, "", "ansi_green")
            elif part == '[BG_YELLOW]':
                self.terminal_text.insert(tk.END, "", "ansi_yellow")
            elif part == '[BG_BLUE]':
                self.terminal_text.insert(tk.END, "", "ansi_blue")
            elif part == '[BG_MAGENTA]':
                self.terminal_text.insert(tk.END, "", "ansi_magenta")
            elif part == '[BG_CYAN]':
                self.terminal_text.insert(tk.END, "", "ansi_cyan")
            elif part == '[BG_WHITE]':
                self.terminal_text.insert(tk.END, "", "ansi_white")
            else:
                # Insertar texto normal sin formato
                self.terminal_text.insert(tk.END, part)
    
    def on_terminal_keypress(self, event):
        """Manejar eventos de teclado en el terminal"""
        # Verificar si es una combinación de teclas para copiar
        if event.state & 0x4:  # Ctrl está presionado
            if event.keysym == 'c':  # Ctrl+C
                self.copy_selected_text(self.terminal_text)
                return "break"  # Evitar que se procese como entrada normal
            elif event.keysym == 'a':  # Ctrl+A
                self.terminal_text.tag_add(tk.SEL, "1.0", tk.END)  # Seleccionar todo
                return "break"

        if not self.is_connected:
            return  # Ignorar si no estamos conectados

        # Permitir ciertas teclas especiales
        if event.keysym in ['Up', 'Down', 'Left', 'Right', 'Home', 'End', 'Delete', 'BackSpace']:
            return  # Permitir que se manejen normalmente

        # Determinar qué tipo de conexión está activa y enviar la tecla apropiadamente
        if self.ssh_thread and hasattr(self.ssh_thread, 'app') and self.ssh_thread.app.shell:
            # Enviar la tecla al servidor SSH
            self.ssh_thread.app.shell.send(event.char)
        elif self.serial_thread:
            # Enviar la tecla al puerto serie
            self.serial_thread.send_data(event.char)

        # Evitar que la tecla se inserte en el widget de texto
        return "break"

    def copy_selected_text(self, text_widget):
        """Copiar el texto seleccionado al portapapeles"""
        try:
            selected_text = text_widget.get(tk.SEL_FIRST, tk.SEL_LAST)
            self.root.clipboard_clear()
            self.root.clipboard_append(selected_text)
        except tk.TclError:
            # No hay texto seleccionado, copiar todo el contenido
            all_text = text_widget.get("1.0", tk.END)
            self.root.clipboard_clear()
            self.root.clipboard_append(all_text)

    def create_context_menu(self, event):
        """Crear menú contextual para copiar texto"""
        # Identificar el widget que recibió el evento
        widget = event.widget

        # Crear el menú contextual
        context_menu = tk.Menu(self.root, tearoff=0)

        # Añadir opciones al menú
        context_menu.add_command(label="Copiar", command=lambda: self.copy_selected_text(widget))
        context_menu.add_command(label="Seleccionar Todo", command=lambda: self.select_all_text(widget))
        context_menu.add_separator()
        context_menu.add_command(label="Copiar Todo", command=lambda: self.copy_all_text(widget))

        # Mostrar el menú en la posición del mouse
        try:
            context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            context_menu.grab_release()

    def select_all_text(self, text_widget):
        """Seleccionar todo el texto en el widget"""
        text_widget.tag_add(tk.SEL, "1.0", tk.END)

    def copy_all_text(self, text_widget):
        """Copiar todo el texto del widget al portapapeles"""
        all_text = text_widget.get("1.0", tk.END)
        self.root.clipboard_clear()
        self.root.clipboard_append(all_text)

    def on_logs_keypress(self, event):
        """Manejar eventos de teclado en el área de logs"""
        # Verificar si es una combinación de teclas para copiar
        if event.state & 0x4:  # Ctrl está presionado
            if event.keysym == 'c':  # Ctrl+C
                self.copy_selected_text(self.logs_text)
                return "break"  # Evitar que se procese como entrada normal
            elif event.keysym == 'a':  # Ctrl+A
                self.logs_text.tag_add(tk.SEL, "1.0", tk.END)  # Seleccionar todo
                return "break"

        return "break"  # No permitir edición en el área de logs
    
    def connect_ssh(self):
        hostname = self.hostname_var.get()
        username = self.username_var.get()
        password = self.password_var.get()
        port = self.port_var.get()

        if not hostname or not username or not password:
            messagebox.showerror("Error", "Por favor complete todos los campos requeridos")
            return

        # Limpiar terminal
        self.terminal_text.delete(1.0, tk.END)

        # Mostrar mensaje de conexión
        self.terminal_text.insert(tk.END, f"Conectando a {hostname}:{port} como {username}...\n")
        self.terminal_text.see(tk.END)

        # Crear y arrancar el hilo SSH
        self.ssh_thread = SSHThread(self.app, hostname, username, password, port, self.terminal_queue)
        self.ssh_thread.start()
        self.is_connected = True
    
    def connect_serial(self):
        port = self.serial_port_var.get()
        baudrate = self.serial_baudrate_var.get()

        if not port:
            messagebox.showerror("Error", "Por favor seleccione un puerto serie")
            return

        # Limpiar terminal
        self.terminal_text.delete(1.0, tk.END)

        # Mostrar mensaje de conexión
        self.terminal_text.insert(tk.END, f"Conectando al puerto {port} a {baudrate} baudios...\n")
        self.terminal_text.see(tk.END)

        # Crear y arrancar el hilo serie mejorado
        self.serial_thread = ImprovedSerialThread(port, baudrate, self.terminal_queue)
        self.serial_thread.start()
        self.is_connected = True

    def toggle_pause(self):
        """Alternar estado de pausa/reanudación de datos"""
        self.data_paused = not self.data_paused

        if self.data_paused:
            self.pause_button.config(text="⏺️ Reanudar")
        else:
            self.pause_button.config(text="⏸️ Pausar")
            # Mostrar todos los datos almacenados en el buffer
            if self.data_buffer:
                buffered_data = ''.join(self.data_buffer)
                self.terminal_text.insert(tk.END, buffered_data)
                self.terminal_text.see(tk.END)
                # Limpiar el buffer después de mostrar los datos
                self.data_buffer = []

    def disconnect_all(self):
        """Desconectar tanto SSH como serie"""
        # Desconectar SSH si está conectado
        if self.ssh_thread:
            try:
                self.ssh_thread.stop()
            except:
                pass  # Ignorar errores al detener el hilo SSH
            self.ssh_thread = None

        # Desconectar serie si está conectado
        if self.serial_thread:
            try:
                self.serial_thread.stop()
            except:
                pass  # Ignorar errores al detener el hilo serie
            self.serial_thread = None

        self.is_connected = False

        # Mostrar mensaje de desconexión
        self.terminal_text.insert(tk.END, "\nDesconectado.\n")
        self.terminal_text.see(tk.END)

    def on_closing(self):
        """Manejar el cierre de la ventana"""
        # Desconectar todas las conexiones antes de salir
        self.disconnect_all()

        # Esperar un momento para que las conexiones se cierren adecuadamente
        self.root.after(100, self.root.destroy)

    def disconnect_ssh(self):
        if self.ssh_thread:
            self.ssh_thread.stop()
            self.ssh_thread = None

        self.is_connected = False

        # Actualizar botones
        self.connect_ssh_button.config(state=tk.NORMAL)
        # Si no hay conexión serie activa, deshabilitar el botón de desconexión
        if not self.serial_thread:
            self.disconnect_button.config(state=tk.DISABLED)

        # Mostrar mensaje de desconexión
        self.terminal_text.insert(tk.END, "\nDesconectado de SSH.\n")
        self.terminal_text.see(tk.END)
    
    def create_menu(self):
        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)

        # Menú Archivo
        file_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Archivo", menu=file_menu)
        file_menu.add_command(label="Nueva conexión", command=self.add_connection_dialog)
        file_menu.add_command(label="Guardar configuración", command=self.save_config)
        file_menu.add_command(label="Guardar backup", command=self.save_backup)
        file_menu.add_separator()
        file_menu.add_command(label="Salir", command=self.root.quit)

        # Menú Ver
        view_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Ver", menu=view_menu)
        view_menu.add_command(label="Pantalla Completa", command=self.toggle_fullscreen)
        view_menu.add_command(label="Salir de Pantalla Completa", command=self.exit_fullscreen)
        view_menu.add_separator()
        view_menu.add_command(label="Logs en Pantalla Completa", command=self.toggle_logs_fullscreen)

        # Menú Herramientas
        tools_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Herramientas", menu=tools_menu)
        tools_menu.add_command(label="Gestionar conexiones", command=self.manage_connections)
        tools_menu.add_command(label="Configuración de terminal", command=self.terminal_settings)

        # Menú Ayuda
        help_menu = tk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Ayuda", menu=help_menu)
        help_menu.add_command(label="Acerca de", command=self.about_dialog)

    def toggle_fullscreen(self):
        """Activar/desactivar modo pantalla completa"""
        try:
            current_state = self.root.attributes('-fullscreen')
            self.root.attributes('-fullscreen', not current_state)

            # Actualizar el estado del cursor según el modo
            if self.root.attributes('-fullscreen'):
                self.root.config(cursor="none")  # Ocultar cursor en pantalla completa
            else:
                self.root.config(cursor="")  # Mostrar cursor normal
        except tk.TclError:
            # Si hay un error con el atributo fullscreen, intentar alternar con otro método
            try:
                if hasattr(self, '_fullscreen'):
                    self._fullscreen = not self._fullscreen
                else:
                    self._fullscreen = True

                if self._fullscreen:
                    self.root.wm_attributes("-fullscreen", True)
                    self.root.config(cursor="none")
                else:
                    self.root.wm_attributes("-fullscreen", False)
                    self.root.config(cursor="")
            except:
                # Si todo falla, simplemente maximizar la ventana
                try:
                    self.root.state('zoomed')  # Maximizar en Windows/Linux
                except:
                    pass  # Si no se puede maximizar, continuar sin pantalla completa

    def toggle_logs_fullscreen(self):
        """Activar/desactivar modo pantalla completa solo para los logs"""
        if not self.logs_fullscreen_mode:
            # Entrar en modo pantalla completa de logs
            self.enter_logs_fullscreen()
        else:
            # Salir del modo pantalla completa de logs
            self.exit_logs_fullscreen()

    def enter_logs_fullscreen(self):
        """Entrar en modo pantalla completa para los logs"""
        # Guardar el estado actual
        self.original_main_frame_state = {
            'sidebar_visible': True,  # Indicar que el sidebar estaba visible
            'saved_geometry': self.root.geometry(),
            'saved_title': self.root.title()
        }

        # Configurar la ventana para el modo de logs en pantalla completa
        self.root.title("Serial-GM - Terminal en Pantalla Completa")

        # Ocultar todos los elementos excepto el área de terminal/logs
        self.main_content_frame.pack_forget()

        # Expandir el área de terminal/logs para ocupar toda la ventana
        self.terminal_text.pack(fill=tk.BOTH, expand=True)
        self.terminal_text.master.pack(fill=tk.BOTH, expand=True)
        self.terminal_text.master.master.pack(fill=tk.BOTH, expand=True)

        # Crear un botón para salir del modo pantalla completa
        exit_button = tk.Button(
            self.root,
            text="Salir Pantalla Completa",
            command=self.exit_logs_fullscreen,
            bg="#ff6b6b",  # Rojo claro
            fg="white",
            font=("Arial", 12, "bold"),
            relief=tk.RAISED,
            bd=2
        )
        exit_button.place(relx=0.95, rely=0.02, anchor=tk.NE)

        # Guardar referencia del botón para poder eliminarlo después
        self.exit_fullscreen_button = exit_button

        self.logs_fullscreen_mode = True

    def exit_logs_fullscreen(self):
        """Salir del modo pantalla completa de logs"""
        if hasattr(self, 'exit_fullscreen_button'):
            self.exit_fullscreen_button.destroy()

        # Restaurar la interfaz original
        self.terminal_text.master.master.pack_forget()
        self.terminal_text.master.pack_forget()
        self.terminal_text.pack_forget()

        # Restaurar la interfaz completa
        self.create_widgets()

        # Restaurar título original
        self.root.title("Serial-GM - Terminal Serial y SSH")

        self.logs_fullscreen_mode = False

    def exit_fullscreen(self):
        """Salir del modo pantalla completa"""
        try:
            self.root.attributes('-fullscreen', False)
            self.root.config(cursor="")  # Asegurar que el cursor sea visible
        except tk.TclError:
            # Si hay un error, intentar con otro método
            try:
                self.root.wm_attributes("-fullscreen", False)
                self.root.config(cursor="")
            except:
                pass  # Si no se puede, continuar sin cambios
    
    def load_connections(self):
        """Cargar conexiones guardadas en la lista"""
        # Esta función ahora se llama desde la ventana de conexiones guardadas
        # No hace nada aquí ya que la lista se carga en la ventana emergente
        pass
    
    
    def add_connection_dialog(self):
        """Mostrar diálogo para agregar/editar una conexión"""
        dialog = tk.Toplevel(self.root)
        dialog.title("Agregar/Editar Conexión")
        dialog.geometry("400x300")
        dialog.transient(self.root)
        dialog.grab_set()
        
        # Variables para el formulario
        name_var = tk.StringVar()
        hostname_var = tk.StringVar()
        username_var = tk.StringVar()
        port_var = tk.IntVar(value=22)
        description_var = tk.StringVar()
        
        # Campos del formulario
        ttk.Label(dialog, text="Nombre:").grid(row=0, column=0, sticky=tk.W, padx=10, pady=5)
        ttk.Entry(dialog, textvariable=name_var).grid(row=0, column=1, sticky=(tk.W, tk.E), padx=10, pady=5)
        
        ttk.Label(dialog, text="Hostname:").grid(row=1, column=0, sticky=tk.W, padx=10, pady=5)
        ttk.Entry(dialog, textvariable=hostname_var).grid(row=1, column=1, sticky=(tk.W, tk.E), padx=10, pady=5)
        
        ttk.Label(dialog, text="Usuario:").grid(row=2, column=0, sticky=tk.W, padx=10, pady=5)
        ttk.Entry(dialog, textvariable=username_var).grid(row=2, column=1, sticky=(tk.W, tk.E), padx=10, pady=5)
        
        ttk.Label(dialog, text="Puerto:").grid(row=3, column=0, sticky=tk.W, padx=10, pady=5)
        ttk.Entry(dialog, textvariable=port_var).grid(row=3, column=1, sticky=(tk.W, tk.E), padx=10, pady=5)
        
        ttk.Label(dialog, text="Descripción:").grid(row=4, column=0, sticky=tk.W, padx=10, pady=5)
        desc_entry = ttk.Entry(dialog, textvariable=description_var)
        desc_entry.grid(row=4, column=1, sticky=(tk.W, tk.E), padx=10, pady=5)
        
        # Botones
        button_frame = ttk.Frame(dialog)
        button_frame.grid(row=5, column=0, columnspan=2, pady=20)
        
        def save_connection():
            name = name_var.get()
            hostname = hostname_var.get()
            username = username_var.get()
            port = port_var.get()
            description = description_var.get()
            
            if not name or not hostname or not username:
                messagebox.showerror("Error", "Por favor complete los campos obligatorios")
                return
            
            # Agregar conexión
            self.app.add_connection(name, hostname, username, port, description)
            self.app.save_config()
            
            # Recargar lista
            self.load_connections()
            
            dialog.destroy()
        
        ttk.Button(button_frame, text="Guardar", command=save_connection).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Cancelar", command=dialog.destroy).pack(side=tk.LEFT, padx=5)
        
        # Configurar expansión de columnas
        dialog.columnconfigure(1, weight=1)
        dialog.rowconfigure(4, weight=1)
    
    def delete_connection(self):
        """Eliminar la conexión seleccionada"""
        # Mostrar mensaje de advertencia ya que no tenemos una lista visible
        messagebox.showinfo("Información", "Por favor abra la ventana de 'Conexiones Guardadas' para eliminar conexiones")
    
    def save_config(self):
        """Guardar configuración actual"""
        self.app.save_config()
        messagebox.showinfo("Éxito", "Configuración guardada correctamente")
    
    def manage_connections(self):
        """Ventana para gestionar conexiones"""
        self.add_connection_dialog()
    
    def terminal_settings(self):
        """Configuración de terminal"""
        dialog = tk.Toplevel(self.root)
        dialog.title("Configuración del Terminal")
        dialog.geometry("400x300")
        dialog.transient(self.root)
        dialog.grab_set()

        # Frame para contener los controles
        settings_frame = ttk.Frame(dialog, padding="10")
        settings_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        settings_frame.columnconfigure(1, weight=1)

        # Tamaño de fuente
        ttk.Label(settings_frame, text="Tamaño de Fuente:").grid(row=0, column=0, sticky=tk.W, padx=(0, 5), pady=5)
        font_size_spinbox = ttk.Spinbox(settings_frame, from_=8, to=72, textvariable=self.terminal_font_size, width=10)
        font_size_spinbox.grid(row=0, column=1, sticky=(tk.W, tk.E), padx=(0, 5), pady=5)

        # Tipo de fuente
        ttk.Label(settings_frame, text="Fuente:").grid(row=1, column=0, sticky=tk.W, padx=(0, 5), pady=5)
        font_family_combo = ttk.Combobox(settings_frame, textvariable=self.terminal_font_family, values=[
            "Courier New", "Consolas", "Monaco", "Lucida Console", "Andale Mono", "DejaVu Sans Mono"
        ])
        font_family_combo.grid(row=1, column=1, sticky=(tk.W, tk.E), padx=(0, 5), pady=5)

        # Tema
        ttk.Label(settings_frame, text="Tema:").grid(row=2, column=0, sticky=tk.W, padx=(0, 5), pady=5)
        theme_combo = ttk.Combobox(settings_frame, textvariable=self.terminal_theme, values=["light", "dark"])
        theme_combo.grid(row=2, column=1, sticky=(tk.W, tk.E), padx=(0, 5), pady=5)

        # Configuración de terminal
        ttk.Label(settings_frame, text="Dimensiones:").grid(row=3, column=0, sticky=tk.W, padx=(0, 5), pady=5)

        # Ancho
        ttk.Label(settings_frame, text="Ancho:").grid(row=4, column=0, sticky=tk.W, padx=(20, 5), pady=2)
        width_var = tk.IntVar(value=self.app.config.get("terminal_settings", {}).get("window_width", 800))
        width_spinbox = ttk.Spinbox(settings_frame, from_=400, to=2000, textvariable=width_var, width=10)
        width_spinbox.grid(row=4, column=1, sticky=(tk.W,), padx=(0, 5), pady=2)

        # Alto
        ttk.Label(settings_frame, text="Alto:").grid(row=5, column=0, sticky=tk.W, padx=(20, 5), pady=2)
        height_var = tk.IntVar(value=self.app.config.get("terminal_settings", {}).get("window_height", 600))
        height_spinbox = ttk.Spinbox(settings_frame, from_=300, to=1500, textvariable=height_var, width=10)
        height_spinbox.grid(row=5, column=1, sticky=(tk.W,), padx=(0, 5), pady=2)

        # Botones
        button_frame = ttk.Frame(dialog)
        button_frame.grid(row=1, column=0, pady=20)

        def save_settings():
            # Actualizar la configuración
            terminal_settings = self.app.config.get("terminal_settings", {})
            terminal_settings.update({
                "font_size": int(self.terminal_font_size.get()),
                "font_family": self.terminal_font_family.get(),
                "theme": self.terminal_theme.get(),
                "window_width": int(width_var.get()),
                "window_height": int(height_var.get())
            })
            self.app.config["terminal_settings"] = terminal_settings

            # Aplicar la configuración al terminal si está disponible
            self.apply_terminal_settings()

            # Guardar la configuración
            self.app.save_config()

            dialog.destroy()

        ttk.Button(button_frame, text="Guardar", command=save_settings).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="Cancelar", command=dialog.destroy).pack(side=tk.LEFT, padx=5)

        # Configurar expansión de columnas
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(0, weight=1)

    def apply_terminal_settings(self):
        """Aplicar la configuración del terminal al widget de texto"""
        font_size = self.app.config.get("terminal_settings", {}).get("font_size", 12)
        font_family = self.app.config.get("terminal_settings", {}).get("font_family", "Courier New")

        # Aplicar fuente al terminal
        import tkinter.font as tkFont
        font = tkFont.Font(family=font_family, size=font_size)
        self.terminal_text.configure(font=font)

        # Aplicar tema
        theme = self.app.config.get("terminal_settings", {}).get("theme", "dark")
        if theme == "dark":
            self.terminal_text.configure(
                bg="#000000",
                fg="#00FF00",
                insertbackground="#00FF00"
            )
        else:
            self.terminal_text.configure(
                bg="#FFFFFF",
                fg="#000000",
                insertbackground="#000000"
            )

        # Cambiar dimensiones de la ventana si es necesario
        width = self.app.config.get("terminal_settings", {}).get("window_width", 800)
        height = self.app.config.get("terminal_settings", {}).get("window_height", 600)
        self.root.geometry(f"{width}x{height}")

        # Obtener configuración de rendimiento
        self.max_terminal_lines = self.app.config.get("terminal_settings", {}).get("max_lines", 1000)
        # Ajustar el intervalo de actualización de la cola (en ms)
        self.queue_update_interval = self.app.config.get("terminal_settings", {}).get("update_interval", 50)
    
    def about_dialog(self):
        """Diálogo de información 'Acerca de'"""
        messagebox.showinfo("Acerca de", "Serial-GM - Terminal Serial y SSH\nVersión 1.0\nInterfaz gráfica con tkinter")

    def save_backup(self):
        """Guardar backup de los datos en una ruta específica"""
        from tkinter import filedialog

        # Pedir al usuario que seleccione la ubicación y nombre del archivo
        file_path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Archivos de texto", "*.txt"), ("Todos los archivos", "*.*")],
            title="Guardar backup de datos"
        )

        if file_path:
            try:
                # Obtener todo el contenido del terminal
                terminal_content = self.terminal_text.get(1.0, tk.END)

                # Escribir en el archivo
                with open(file_path, 'w', encoding='utf-8') as file:
                    file.write(terminal_content)

                messagebox.showinfo("Éxito", f"Backup guardado correctamente en:\n{file_path}")
            except Exception as e:
                messagebox.showerror("Error", f"No se pudo guardar el backup:\n{str(e)}")

    def log_message(self, message):
        """Agregar mensaje a la ventana de logs"""
        self.terminal_text.insert(tk.END, "[LOG] " + message + "\n")
        self.terminal_text.see(tk.END)


def main():
    root = tk.Tk()
    app = SerialGMGUI(root)

    # Iniciar el loop principal de la GUI
    root.mainloop()


if __name__ == "__main__":
    main()