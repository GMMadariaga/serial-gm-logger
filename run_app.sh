#!/bin/bash

# Script para ejecutar la aplicación Serial-GM

# Cambiar al directorio del proyecto
cd "$(dirname "$0")"

# Activar el entorno virtual
source serial-gm-env/bin/activate

# Ejecutar la aplicación
python src/main.py