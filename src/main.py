"""
Main application file for Enhanced PuTTY
"""
import os
import sys
import json
import logging
import paramiko
import threading
import select
import socket
from datetime import datetime
from pyte import Screen, Stream


class EnhancedPuTTY:
    def __init__(self, config_path="config/default_config.json"):
        self.config_path = config_path
        self.config = self.load_config()
        self.ssh_client = None
        self.shell = None
        self.setup_logging()

    def load_config(self, config_path=None):
        """Load configuration from JSON file"""
        path = config_path or self.config_path
        try:
            with open(path, 'r') as f:
                config = json.load(f)
                # Merge with default config to ensure all fields exist
                default_config = self.get_default_config()
                self.config = self.merge_configs(default_config, config)
                return self.config
        except FileNotFoundError:
            print(f"Config file {path} not found. Creating with default configuration.")
            self.logger.warning(f"Config file {path} not found. Creating with default configuration.")
            self.config = self.get_default_config()
            self.save_config(path)
            return self.config

    def save_config(self, config_path=None):
        """Save current configuration to JSON file"""
        path = config_path or self.config_path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            json.dump(self.config, f, indent=4)
        self.logger.info(f"Configuration saved to {path}")

    def merge_configs(self, default, override):
        """Merge default config with override config recursively"""
        for key, value in override.items():
            if isinstance(value, dict) and key in default and isinstance(default[key], dict):
                default[key] = self.merge_configs(default[key], value)
            else:
                default[key] = value
        return default

    def get_default_config(self):
        """Return default configuration"""
        return {
            "connections": [],
            "terminal_settings": {
                "font_size": 12,
                "font_family": "Courier New",
                "theme": "dark",
                "window_width": 800,
                "window_height": 600,
                "max_lines": 1000,  # Máximo número de líneas en el terminal
                "update_interval": 50  # Intervalo de actualización en ms
            },
            "logging": {
                "enabled": True,
                "level": "INFO",
                "backup_count": 5
            }
        }

    def add_connection(self, name, hostname, username, port=22, description=""):
        """Add a new connection profile to the configuration"""
        new_connection = {
            "name": name,
            "hostname": hostname,
            "username": username,
            "port": port,
            "description": description,
            "last_used": None
        }

        # Check if connection with same name already exists
        for i, conn in enumerate(self.config["connections"]):
            if conn["name"] == name:
                self.config["connections"][i] = new_connection
                self.logger.info(f"Updated connection profile: {name}")
                return

        self.config["connections"].append(new_connection)
        self.logger.info(f"Added new connection profile: {name}")

    def get_connection(self, name):
        """Get a connection profile by name"""
        for conn in self.config["connections"]:
            if conn["name"] == name:
                return conn
        return None

    def setup_logging(self):
        """Setup logging system with file rotation"""
        log_config = self.config.get("logging", {})

        if log_config.get("enabled", True):
            log_level = getattr(logging, log_config.get("level", "INFO"))

            # Create logs directory if it doesn't exist
            os.makedirs("logs", exist_ok=True)

            # Setup file handler with rotation
            self.log_filename = f"logs/session_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

            # Create custom logger for this class
            self.logger = logging.getLogger('EnhancedPuTTY')
            self.logger.setLevel(log_level)

            # Clear any existing handlers
            self.logger.handlers.clear()

            # Create file handler with rotation
            file_handler = logging.FileHandler(self.log_filename)
            file_handler.setLevel(log_level)

            # Create console handler
            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setLevel(log_level)

            # Create formatter
            formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
            file_handler.setFormatter(formatter)
            console_handler.setFormatter(formatter)

            # Add handlers to logger
            self.logger.addHandler(file_handler)
            self.logger.addHandler(console_handler)

            self.logger.info("Enhanced PuTTY initialized")

    def connect_ssh(self, hostname, username, password=None, port=22, private_key_path=None):
        """Connect to SSH server with authentication options"""
        try:
            self.logger.info(f"Attempting SSH connection to {username}@{hostname}:{port}")

            self.ssh_client = paramiko.SSHClient()
            self.ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

            # Connect with either password or private key
            if private_key_path and os.path.exists(private_key_path):
                private_key = paramiko.RSAKey.from_private_key_file(private_key_path)
                self.ssh_client.connect(hostname, port=port, username=username, pkey=private_key)
            elif password:
                self.ssh_client.connect(hostname, port=port, username=username, password=password)
            else:
                raise ValueError("Either password or private key path must be provided")

            # Open an interactive shell
            self.shell = self.ssh_client.invoke_shell()
            self.logger.info(f"Successfully connected to {hostname}")

            # Start listening for incoming data
            self.start_terminal_session()

            return True

        except Exception as e:
            self.logger.error(f"SSH connection failed: {str(e)}")
            print(f"Connection failed: {str(e)}")
            return False

    def start_terminal_session(self):
        """Start the terminal session to handle input/output"""
        if not self.shell:
            self.logger.error("No active shell session")
            return

        # Create a screen and stream for terminal emulation
        self.screen = Screen(80, 24)
        self.stream = Stream(self.screen)

        # Handle user input and server responses simultaneously
        try:
            while self.shell and self.shell.active:
                # Check for user input (non-blocking)
                import select
                ready, _, _ = select.select([sys.stdin], [], [], 0.1)  # 0.1 second timeout

                if ready:
                    user_input = sys.stdin.readline().strip()

                    if user_input.lower() == 'exit' or user_input.lower() == 'quit':
                        break

                    # Send user input to remote server
                    self.shell.send(user_input + '\n')

                # Check for data from the server
                if self.shell.recv_ready():
                    data = self.shell.recv(1024).decode('utf-8')
                    if data:
                        # Process the received data
                        self.stream.feed(data)

                        # Print to local terminal
                        print(data, end='', flush=True)

                        # Log the received data
                        self.logger.info(f"Received: {data.strip()}")

        except KeyboardInterrupt:
            print("\nDisconnecting...")
        finally:
            self.disconnect()

    def disconnect(self):
        """Close the SSH connection"""
        if self.shell:
            self.shell.close()
        if self.ssh_client:
            self.ssh_client.close()
        self.logger.info("SSH connection closed")

    def backup_logs(self):
        """Backup logs to backup folder with rotation"""
        import shutil
        from pathlib import Path

        backup_dir = "backup/logs"
        os.makedirs(backup_dir, exist_ok=True)

        # Copy current log file to backup
        if hasattr(self, 'log_filename'):
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            backup_filename = f"{backup_dir}/session_backup_{timestamp}.log"
            shutil.copy2(self.log_filename, backup_filename)
            self.logger.info(f"Log backed up to {backup_filename}")

            # Manage backup rotation based on config
            backup_count = self.config.get("logging", {}).get("backup_count", 5)
            self.rotate_backups(backup_dir, backup_count)

    def rotate_backups(self, backup_dir, max_backups):
        """Rotate backup files keeping only the most recent ones"""
        backup_path = Path(backup_dir)
        backup_files = list(backup_path.glob("*.log"))

        # Sort by modification time (newest first)
        backup_files.sort(key=lambda x: x.stat().st_mtime, reverse=True)

        # Remove older backups if we have more than max_backups
        for old_backup in backup_files[max_backups:]:
            try:
                old_backup.unlink()
                self.logger.info(f"Removed old backup: {old_backup}")
            except OSError as e:
                self.logger.error(f"Failed to remove old backup {old_backup}: {e}")

    def log_message(self, level, message):
        """Log a message with the specified level"""
        if hasattr(self, 'logger'):
            getattr(self.logger, level.lower(), self.logger.info)(message)
        else:
            # Fallback to basic logging if logger isn't set up
            getattr(logging, level.lower(), logging.info)(message)


def main():
    app = EnhancedPuTTY()

    # Ejemplo de uso
    print("Enhanced PuTTY - Terminal SSH Mejorado")
    print("=" * 40)

    # Agregar una conexión de ejemplo
    app.add_connection("servidor_ejemplo", "192.168.1.100", "usuario", 22, "Servidor de prueba")

    # Guardar la configuración actualizada
    app.save_config()

    # Cargar configuración (esto se hace automáticamente en __init__, pero mostramos cómo hacerlo explícitamente)
    # app.load_config()

    # Obtener una conexión específica
    conn = app.get_connection("servidor_ejemplo")
    if conn:
        print(f"Conexión encontrada: {conn['name']} -> {conn['hostname']}")

    # Conectar a un servidor SSH (descomentar para usar)
    # app.connect_ssh(conn['hostname'], conn['username'], "contraseña", conn['port'])

    # Hacer backup de logs (descomentar para usar)
    # app.backup_logs()


if __name__ == "__main__":
    main()