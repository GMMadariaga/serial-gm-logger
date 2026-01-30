"""
Mejoras para la terminal serial
"""
import serial
import threading
import queue
import re


class ImprovedSerialThread(threading.Thread):
    """Thread mejorado para manejar la conexión serie sin bloquear la GUI"""
    def __init__(self, port, baudrate, terminal_queue, encoding='utf-8'):
        super().__init__()
        self.port = port
        self.baudrate = baudrate
        self.terminal_queue = terminal_queue
        self.encoding = encoding
        self.serial_conn = None
        self.stop_event = threading.Event()
        self.buffer = b""  # Buffer para manejar fragmentos de datos
        # Buffer para acumular datos antes de enviarlos a la GUI para mayor eficiencia
        self.output_buffer = ""
        self.output_buffer_lock = threading.Lock()

    def run(self):
        try:
            # Abrir conexión serie
            self.serial_conn = serial.Serial(self.port, self.baudrate, timeout=1)

            # Mantener el hilo activo mientras haya conexión
            while not self.stop_event.is_set():
                try:
                    if self.serial_conn.in_waiting > 0:
                        # Leer datos disponibles
                        raw_data = self.serial_conn.read(min(self.serial_conn.in_waiting, 1024))  # Limitar tamaño de lectura

                        # Añadir al buffer
                        self.buffer += raw_data

                        # Intentar decodificar el buffer completo
                        try:
                            # Decodificar como UTF-8
                            decoded_data = self.buffer.decode(self.encoding, errors='replace')

                            # Si se decodificó correctamente, limpiar el buffer
                            self.buffer = b""

                            if decoded_data:
                                # Procesar secuencias ANSI para colores
                                processed_data = self.process_ansi_sequences(decoded_data)

                                # Acumular en el buffer de salida
                                with self.output_buffer_lock:
                                    self.output_buffer += processed_data

                                    # Si el buffer de salida alcanza cierto tamaño, enviarlo
                                    if len(self.output_buffer) >= 50:  # Umbral para enviar datos
                                        self.terminal_queue.put(('output', self.output_buffer))
                                        self.output_buffer = ""  # Limpiar buffer de salida

                        except UnicodeDecodeError:
                            # Si hay un error de decodificación, mantener parte en el buffer
                            # Esto puede suceder cuando se reciben datos fragmentados
                            if len(self.buffer) > 1000:  # Límite para evitar buffer infinito
                                # Decodificar con error='replace' para manejar bytes problemáticos
                                decoded_data = self.buffer.decode(self.encoding, errors='replace')
                                self.buffer = b""

                                if decoded_data:
                                    processed_data = self.process_ansi_sequences(decoded_data)
                                    with self.output_buffer_lock:
                                        self.output_buffer += processed_data

                                        # Enviar inmediatamente si hay datos
                                        if len(self.output_buffer) > 0:
                                            self.terminal_queue.put(('output', self.output_buffer))
                                            self.output_buffer = ""

                    # Pequeña pausa para no consumir CPU
                    self.stop_event.wait(0.01)

                except (serial.SerialException, OSError) as e:
                    # Manejar desconexión inesperada del dispositivo
                    print(f"Error de puerto serie: {e}")
                    self.terminal_queue.put(('error', f"Puerto serie desconectado: {str(e)}"))
                    break

            # Enviar cualquier dato restante en el buffer de salida al finalizar
            with self.output_buffer_lock:
                if self.output_buffer:
                    self.terminal_queue.put(('output', self.output_buffer))
                    self.output_buffer = ""

        except Exception as e:
            # Vaciar buffer de salida en caso de error
            with self.output_buffer_lock:
                if self.output_buffer:
                    self.terminal_queue.put(('output', self.output_buffer))
                    self.output_buffer = ""
            self.terminal_queue.put(('error', str(e)))
        finally:
            if self.serial_conn and self.serial_conn.is_open:
                self.serial_conn.close()

    def process_ansi_sequences(self, text):
        """
        Procesa secuencias ANSI para preparar el texto para coloreado
        """
        # Patrones para identificar secuencias ANSI comunes
        ansi_escape = re.compile(r'\x1B\[[0-?]*[ -/]*[@-~]')

        # Reemplazar secuencias ANSI con marcadores para posterior procesamiento
        # Esto permite que la GUI pueda aplicar colores apropiadamente
        processed = ansi_escape.sub(self.replace_ansi_color, text)

        return processed

    def replace_ansi_color(self, match):
        """
        Reemplaza secuencias ANSI con marcadores para coloreado
        """
        # En esta implementación, devolvemos el texto con marcadores especiales
        # para que la GUI pueda aplicar colores apropiadamente
        return match.group(0)

    def send_data(self, data):
        """Enviar datos por el puerto serie"""
        if self.serial_conn and self.serial_conn.is_open:
            if isinstance(data, str):
                data = data.encode(self.encoding)
            self.serial_conn.write(data)

    def stop(self):
        # Vaciar buffer de salida antes de detener
        with self.output_buffer_lock:
            if self.output_buffer:
                self.terminal_queue.put(('output', self.output_buffer))
                self.output_buffer = ""

        self.stop_event.set()
        if self.serial_conn and self.serial_conn.is_open:
            self.serial_conn.close()