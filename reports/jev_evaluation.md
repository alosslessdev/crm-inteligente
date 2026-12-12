# Informe de evaluación de JEV

## Resumen

| Métrica | Valor |
| --- | --- |
| Motor | heuristico |
| Origen de las predicciones | fallback_heuristico |
| Modelo | opencode/deepseek-v4.1-flash-free |
| Casos evaluados | 40 |
| Casos correctos (intención + escalado) | 35 |
| Accuracy | 0.8750 |
| Macro F1 | 0.9492 |
| Micro F1 | 0.9500 |
| Umbral de escalado aplicado | 0.6200 |
| Tasa de escalado | 0.4500 |

## Métricas por intención

| Intención | Soporte | Precisión | Recall | F1 | TP | FP | FN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| consulta_pedido | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| soporte_tecnico | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| cotizacion | 4 | 0.8000 | 1.0000 | 0.8889 | 4 | 1 | 0 |
| cancelacion | 4 | 1.0000 | 0.7500 | 0.8571 | 3 | 0 | 1 |
| queja | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| actualizar_contacto | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| saludo | 4 | 0.8000 | 1.0000 | 0.8889 | 4 | 1 | 0 |
| dato_sensible | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| solicita_humano | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| consulta_general | 4 | 1.0000 | 0.7500 | 0.8571 | 3 | 0 | 1 |

## Matriz de confusión

| Real \ Predicha | consulta_pedido | soporte_tecnico | cotizacion | cancelacion | queja | actualizar_contacto | saludo | dato_sensible | solicita_humano | consulta_general |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| consulta_pedido | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| soporte_tecnico | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| cotizacion | 0 | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| cancelacion | 0 | 0 | 1 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| queja | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 0 | 0 | 0 |
| actualizar_contacto | 0 | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 0 | 0 |
| saludo | 0 | 0 | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 0 |
| dato_sensible | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 | 0 | 0 |
| solicita_humano | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 | 0 |
| consulta_general | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 3 |

## Escalado

| Métrica | Valor |
| --- | --- |
| Precisión | 0.8333 |
| Recall | 0.9375 |
| F1 | 0.8824 |
| TP | 15 |
| FP | 3 |
| FN | 1 |
| Tasa de escalado | 0.4500 |

## Barrido de umbrales

| Umbral | Tasa escalado | Precisión | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- | --- |
| 0.4000 | 0.3750 | 1.0000 | 0.9375 | 0.9677 | 0.9500 |
| 0.4500 | 0.3750 | 1.0000 | 0.9375 | 0.9677 | 0.9500 |
| 0.5000 | 0.3750 | 1.0000 | 0.9375 | 0.9677 | 0.9500 |
| 0.5500 | 0.3750 | 1.0000 | 0.9375 | 0.9677 | 0.9500 |
| 0.6000 | 0.4500 | 0.8333 | 0.9375 | 0.8824 | 0.8750 |
| 0.6500 | 0.4750 | 0.8421 | 1.0000 | 0.9143 | 0.8750 |
| 0.7000 | 0.4750 | 0.8421 | 1.0000 | 0.9143 | 0.8750 |
| 0.7500 | 0.8000 | 0.5000 | 1.0000 | 0.6667 | 0.5750 |
| 0.8000 | 0.8000 | 0.5000 | 1.0000 | 0.6667 | 0.5750 |
| 0.8500 | 0.8000 | 0.5000 | 1.0000 | 0.6667 | 0.5750 |
| 0.9000 | 0.8000 | 0.5000 | 1.0000 | 0.6667 | 0.5750 |

## Errores (5)

| ID | Texto | Real | Predicho | Confianza | Escalado real | Escalado predicho |
| --- | --- | --- | --- | --- | --- | --- |
| JEV-013 | Quiero cancelar mi suscripción del plan, ya no la necesito. | cancelacion | cotizacion | 0.6200 | True | False |
| JEV-037 | ¿A qué hora abren mañana? Estoy en Rosario. | consulta_general | consulta_general | 0.5500 | False | True |
| JEV-038 | ¿Eso es posible? Es que no termino de entender las condiciones. | consulta_general | consulta_general | 0.5500 | False | True |
| JEV-039 | Tengo una duda general sobre el funcionamiento del servicio. | consulta_general | consulta_general | 0.5500 | False | True |
| JEV-040 | Solo era para hacer una consulta, nada más, gracias por la atención. | consulta_general | saludo | 0.7400 | False | False |
