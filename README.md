# Enhanced PuTTY - README

## Descripción
Terminal SSH mejorado similar a PuTTY con funcionalidades adicionales como guardado de configuraciones en JSON y manejo de logs.

## Características
- Conexión SSH segura
- Configuración guardada en formato JSON
- Sistema de logs con respaldo automático
- Interfaz configurable

## Instalación
1. Clonar el repositorio
2. Crear entorno virtual: `python -m venv venv`
3. Activar entorno virtual:
   - Linux/Mac: `source venv/bin/activate`
   - Windows: `venv\Scripts\activate`
4. Instalar dependencias: `pip install -r requirements.txt`

## Uso
```bash
python src/main.py
```

## Estructura del proyecto
- `config/` - Archivos de configuración
- `logs/` - Registros de sesiones
- `backup/` - Copias de seguridad
- `src/` - Código fuente