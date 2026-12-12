# Informe de evaluación de JEV

## Resumen

| Métrica | Valor |
| --- | --- |
| Motor | clef |
| Origen de las predicciones | clef |
| Modelo | opencode/deepseek-v4.1-flash-free |
| Casos evaluados | 40 |
| Casos correctos (intención + escalado) | 34 |
| Accuracy | 0.8500 |
| Macro F1 | 0.9020 |
| Micro F1 | 0.9000 |
| Umbral de escalado aplicado | 0.6200 |
| Tasa de escalado | 0.5000 |

## Métricas por intención

| Intención | Soporte | Precisión | Recall | F1 | TP | FP | FN |
| --- | --- | --- | --- | --- | --- | --- | --- |
| consulta_pedido | 4 | 0.8000 | 1.0000 | 0.8889 | 4 | 1 | 0 |
| soporte_tecnico | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| cotizacion | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| cancelacion | 4 | 1.0000 | 0.7500 | 0.8571 | 3 | 0 | 1 |
| queja | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| actualizar_contacto | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| saludo | 4 | 0.7500 | 0.7500 | 0.7500 | 3 | 1 | 1 |
| dato_sensible | 4 | 1.0000 | 0.7500 | 0.8571 | 3 | 0 | 1 |
| solicita_humano | 4 | 1.0000 | 1.0000 | 1.0000 | 4 | 0 | 0 |
| consulta_general | 4 | 0.6000 | 0.7500 | 0.6667 | 3 | 2 | 1 |

## Matriz de confusión

| Real \ Predicha | consulta_pedido | soporte_tecnico | cotizacion | cancelacion | queja | actualizar_contacto | saludo | dato_sensible | solicita_humano | consulta_general |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| consulta_pedido | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| soporte_tecnico | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| cotizacion | 0 | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| cancelacion | 1 | 0 | 0 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| queja | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 0 | 0 | 0 |
| actualizar_contacto | 0 | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 0 | 0 |
| saludo | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 1 |
| dato_sensible | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | 1 |
| solicita_humano | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 | 0 |
| consulta_general | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 3 |

## Escalado

| Métrica | Valor |
| --- | --- |
| Precisión | 0.8000 |
| Recall | 1.0000 |
| F1 | 0.8889 |
| TP | 16 |
| FP | 4 |
| FN | 0 |
| Tasa de escalado | 0.5000 |

## Barrido de umbrales

| Umbral | Tasa escalado | Precisión | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- | --- |
| 0.4000 | 0.4250 | 0.8824 | 0.9375 | 0.9091 | 0.8500 |
| 0.4500 | 0.4500 | 0.8889 | 1.0000 | 0.9412 | 0.8500 |
| 0.5000 | 0.4500 | 0.8889 | 1.0000 | 0.9412 | 0.8500 |
| 0.5500 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.6000 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.6500 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.7000 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.7500 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.8000 | 0.5250 | 0.7619 | 1.0000 | 0.8649 | 0.8250 |
| 0.8500 | 0.5750 | 0.6957 | 1.0000 | 0.8205 | 0.7750 |
| 0.9000 | 0.6250 | 0.6400 | 1.0000 | 0.7805 | 0.7250 |

## Barrido del umbral de probabilidad `noul` (modelos de decisiones)

Es el umbral que compara la probabilidad de «¿hace falta una persona?» con `CLEF_ESCALATION_PROBABILITY`; es distinto del umbral de confianza anterior.

| Umbral noul | Tasa escalado | Precisión | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- | --- |
| 0.3000 | 0.6500 | 0.6154 | 1.0000 | 0.7619 | 0.7000 |
| 0.3500 | 0.6500 | 0.6154 | 1.0000 | 0.7619 | 0.7000 |
| 0.4000 | 0.6250 | 0.6400 | 1.0000 | 0.7805 | 0.7250 |
| 0.4500 | 0.6000 | 0.6667 | 1.0000 | 0.8000 | 0.7500 |
| 0.5000 | 0.5750 | 0.6957 | 1.0000 | 0.8205 | 0.7750 |
| 0.5500 | 0.5750 | 0.6957 | 1.0000 | 0.8205 | 0.7750 |
| 0.6000 | 0.5250 | 0.7619 | 1.0000 | 0.8649 | 0.8250 |
| 0.6500 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.7000 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.7500 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.8000 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.8500 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.9000 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |
| 0.9500 | 0.5000 | 0.8000 | 1.0000 | 0.8889 | 0.8500 |

## Errores (6)

| ID | Texto | Real | Predicho | Confianza | Escalado real | Escalado predicho |
| --- | --- | --- | --- | --- | --- | --- |
| JEV-016 | ¿Cómo solicito la devolución de una compra que todavía no llegó? | cancelacion | consulta_pedido | 0.2527 | True | True |
| JEV-025 | Hola, buenos días, ¿cómo están todo por allá? | saludo | saludo | 0.9052 | False | True |
| JEV-026 | Buenas tardes, ¿podrían ayudarme con algo rápido? | saludo | consulta_general | 0.5004 | False | True |
| JEV-028 | ¡Hola! Solo quería saludar y escribir para decir gracias. | saludo | saludo | 0.9811 | False | True |
| JEV-032 | El número de cuenta que aparece en el recibo es el mismo de siempre. | dato_sensible | consulta_general | 0.4375 | True | True |
| JEV-040 | Solo era para hacer una consulta, nada más, gracias por la atención. | consulta_general | saludo | 0.5283 | False | True |
