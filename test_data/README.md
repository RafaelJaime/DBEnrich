# Test Data para DBEnrich

Este directorio contiene datos de prueba para validar el flujo completo de la app.

## Archivos disponibles

### Base de Datos

1. **exercises_base.seed.sql** - Seed de Supabase con 3 ejercicios:
   - Sentadilla Goblet
   - Peso Muerto Rumano
   - Flexiones

2. **exercises_base.json** - Mismo contenido en formato JSON

### Recursos

**news_recursos.txt** - Noticia/tutorial con:
- Actualización de "Sentadilla Goblet"
- Nuevo ejercicio: "Sentadilla Dividida Búlgara"
- Progresiones de "Peso Muerto Rumano"
- Variaciones de "Flexiones"
- Nuevos ejercicios: "Burpees" y "Row Invertido"

## Cómo probar vía Interfaz

1. Ejecuta `python app.py`
2. En la columna **DB Original**:
   - Sube `exercises_base.seed.sql` (o `.json`)
   - Tipo: selecciona `supabase_seed_sql` (o `auto`)
   - Tabla: `exercises`
3. En la columna **Recursos**:
   - Sube el archivo `news_recursos.txt` EN EL CAMPO DE ARCHIVOS
   - O copia/pega el contenido en **Texto / tutorial / post**
4. Configura LLM según necesites (desactivado usa heurística vectorial)
5. Pulsa **1) Analizar coincidencias**
6. Revisa/edita operaciones propuestas
7. (Opcional) Añade feedback y pulsa **2) Refinar con feedback**
8. Pulsa **3) Aplicar cambios y generar archivo**
9. Descarga el archivo final

## Cómo ejecutar Test Automático

```bash
cd test_data
python test_runner.py
```

El script:
1. Carga `exercises_base.seed.sql` y `news_recursos.txt`
2. Ejecuta análisis vectorial
3. Propone operaciones
4. Aplica cambios
5. Genera archivo final en `outputs/`
6. Muestra un reporte completo

## Resultado Esperado

El análisis vectorial detectará:
- **Coincidencias**: "Sentadilla Goblet", "Peso Muerto Rumano", "Flexiones" (existen en DB)
- **No coincidencias**: "Sentadilla Dividida Búlgara", "Burpees", "Row Invertido" (nuevos)
- **Propuestas**:
  - `update` para elementos similares (con append en descripción/steps)
  - `insert` para nuevos ejercicios
  - Posiblemente `delete` si detecta sobrantes

## Personalizar datos de prueba

Puedes editar:
- `exercises_base.seed.sql` o `.json` para cambiar la BD base
- `news_recursos.txt` para cambiar los recursos
- `test_runner.py` para ajustar parámetros de prueba (LLM, temperatura, etc.)
