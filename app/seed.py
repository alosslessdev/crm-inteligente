"""Datos de demostración: contactos, conocimiento, pedidos e historial de conversaciones."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from . import rag
from .db import ActionLog, Contact, Conversation, KnowledgeDoc, Message, Order, SessionLocal, Solicitud, Ticket, User, now, init_db
from .jev import heuristic_classify
from .security import hash_password

DEMO_PASSWORD = "demo1234"

USERS = [
    ("admin@crm.demo", "Lucía Administradora", "admin"),
    ("agente@crm.demo", "Marco Agente", "agente"),
    ("supervisor@crm.demo", "Nora Supervisora", "supervisor"),
]

CONTACTS = [
    ("María Gómez", "Luna Studio", "maria@lunastudio.mx", "+52 55 1234 5678", "+525512345678", ["web", "whatsapp"], ["diseño", "pyme"]),
    ("Carlos Ruiz", "Ferretería Norte", "carlos@ferreterianorte.com", "+52 81 2222 1010", "+528122221010", ["email", "whatsapp"], ["ferretería"]),
    ("Ana Torres", "Verde Café", "ana@verdecafe.com", "+57 300 555 0142", "+573005550142", ["web", "instagram"], ["café", "retail"]),
    ("Luis Herrera", "Tech Soluciones", "luis@techsoluciones.io", "+34 612 345 678", "+34612345678", ["email", "web"], ["tecnología", "b2b"]),
    ("Sofía Navarro", "Moda Andina", "sofia@modaandina.com", "+51 987 654 321", "+51987654321", ["whatsapp", "instagram"], ["moda"]),
    ("Diego Castillo", "Logística Express", "diego@logisticaexpress.com", "+52 33 4444 9090", "+523344449090", ["email", "web"], ["logística", "b2b"]),
    ("Valentina Peña", "Salud Viva", "valentina@saludviva.com", "+56 9 8765 4321", "+56987654321", ["web", "whatsapp"], ["salud"]),
    ("Javier Mendoza", "Grandes Ligas", "javier@grandesligas.com", "+54 9 11 5555 1212", "+5491155551212", ["email", "instagram"], ["deportes"]),
]

DOCS = [
    ("Política de devoluciones", "Las devoluciones se aceptan dentro de los 30 días naturales posteriores a la entrega. El producto debe estar sin uso y con su empaque original. El reembolso se procesa a el método de pago original en un plazo de 5 a 10 días hábiles.", "postventa", "politicas.pdf"),
    ("Envíos y tiempos de entrega", "Los pedidos se procesan en 24 horas hábiles. La entrega estándar toma de 3 a 5 días hábiles y la express de 1 a 2 días hábiles. El seguimiento se envía por correo electrónico cuando el paquete sale del almacén.", "postventa", "envios.pdf"),
    ("Restablecer contraseña", "Para restablecer tu contraseña abre la pantalla de inicio de sesión y pulsa en Olvidé mi contraseña. Recibirás un correo con un enlace válido por 30 minutos. Si no llega, revisa la carpeta de spam o solicita reenvío.", "soporte", "faq_accesos.md"),
    ("Errores de acceso", "Si aparece el mensaje Error de autenticación, verifica que el correo esté correcto, espera 15 minutos tras varios intentos fallidos y limpia la caché del navegador. Si continúa, el equipo de soporte puede desbloquear la cuenta.", "soporte", "faq_accesos.md"),
    ("Planes y precios", "El plan Básico cuesta 29 dólares al mes e incluye 1 usuario y 500 mensajes. El plan Pro cuesta 79 dólares al mes con 5 usuarios, integraciones y analítica avanzada. El plan Empresa cuesta 199 dólares al mes con usuarios ilimitados y soporte prioritario.", "ventas", "precios_2026.pdf"),
    ("Solicitar una demo", "Las demostraciones duran 30 minutos y se realizan de lunes a viernes de 9:00 a 18:00. Un especialista comercial revisa el caso de uso del cliente y prepara una propuesta personalizada en un plazo de 24 horas.", "ventas", "proceso_comercial.md"),
    ("Horarios de atención", "El horario de atención es de lunes a viernes de 9:00 a 18:00 y sábados de 10:00 a 14:00. Los mensajes recibidos fuera de ese horario se responden el siguiente día hábil.", "general", "horarios.md"),
    ("Actualización de datos de contacto", "Los clientes pueden actualizar su correo electrónico, teléfono o empresa escribiendo los nuevos datos en el chat. El cambio se refleja de inmediato en el directorio de contactos del CRM.", "general", "politicas.pdf"),
]

ORDERS = [
    ("PED-1042", 0, "Lámpara de escritorio Luna", "En camino", 89.9),
    ("PED-1088", 1, "Kit de herramientas 24 piezas", "Entregado", 142.5),
    ("PED-1131", 2, "Cafetera de prensa francesa", "En preparación", 64.0),
    ("PED-1197", 4, "Vestido de verano edición limitada", "En camino", 119.0),
]

SCENARIOS = [
    ("¿Cuánto cuesta el plan Pro?", "cotizacion", False, "cotizacion"),
    ("Mi pedido PED-1042 aún no llega", "consulta_pedido", False, "consulta_pedido"),
    ("No puedo iniciar sesión, aparece un error", "soporte_tecnico", False, "soporte"),
    ("Quiero cancelar mi suscripción", "cancelacion", True, "intervencion_humana"),
    ("El servicio estuvo horrible, quiero queja", "queja", True, "intervencion_humana"),
    ("¿Cómo restablezco mi contraseña?", "soporte_tecnico", False, "soporte"),
    ("Me gustaría agendar una demo", "cotizacion", False, "ventas"),
    ("Actualizar mis datos, mi correo es nuevo@correo.com", "actualizar_contacto", False, "actualizar_contacto"),
    ("Buenos días, ¿hay alguien ahí?", "saludo", False, "soporte"),
    ("¿Cuándo llega el pedido PED-1131?", "consulta_pedido", False, "consulta_pedido"),
    ("Necesito hablar con un agente humano", "solicita_humano", True, "intervencion_humana"),
    ("¿Cuál es el tiempo de entrega estándar?", "consulta_pedido", False, "soporte"),
]

CHANNELS = ["web", "whatsapp", "email", "instagram"]
REPLIES = {
    "cotizacion": "Gracias por tu interés. Tenemos planes Básico, Pro y Empresa. Un especialista puede prepararte una propuesta.",
    "consulta_pedido": "Revisé tu pedido: está en camino y recibirás el seguimiento por correo electrónico.",
    "soporte": "Consulta nuestra documentación: https://ayuda.crm.demo. Si el problema continúa, derivamos a soporte.",
    "ventas": "Podemos agendar una demo de 30 minutos de lunes a viernes. Te compartiré disponibilidad.",
    "actualizar_contacto": "Actualicé tus datos de contacto en el directorio.",
}
AUDIT_ACTIONS = {
    "cotizacion": ("agente_ventas", "registrar_oportunidad"),
    "consulta_pedido": ("agente_ejecutor", "consultar_pedido"),
    "soporte": ("agente_soporte", "consulta_base_conocimiento"),
    "ventas": ("agente_ventas", "registrar_oportunidad"),
    "actualizar_contacto": ("agente_ejecutor", "actualizar_contacto"),
}


def seed_if_empty(db: Session | None = None) -> bool:
    """Carga la demo solo si la base está vacía. Devuelve True si sembró datos."""
    own_session = db is None
    db = db or SessionLocal()
    try:
        if db.query(User).count():
            return False

        for email, name, role in USERS:
            db.add(User(email=email, name=name, role=role, password_hash=hash_password(DEMO_PASSWORD)))
        db.flush()

        contacts = []
        for name, company, email, phone, whatsapp, channels, tags in CONTACTS:
            contact = Contact(
                name=name, company=company, email=email, phone=phone,
                whatsapp=whatsapp, channels=channels, tags=tags,
                notes="Cliente activo del plan de demostración.",
            )
            db.add(contact)
            contacts.append(contact)
        db.flush()

        for title, content, category, source in DOCS:
            db.add(KnowledgeDoc(title=title, content=content, category=category, source=source))
        db.flush()
        rag.rebuild_index(db)

        for code, contact_index, product, status, total in ORDERS:
            db.add(Order(code=code, contact_id=contacts[contact_index].id,
                         product=product, status=status, total=total))
        db.flush()

        db.add(Solicitud(contact_id=contacts[0].id, tipo="devolucion",
                         descripcion="Solicita devolver la lámpara por daño en el empaque.",
                         estado="en_revision"))
        db.add(Solicitud(contact_id=contacts[1].id, tipo="cambio",
                         descripcion="Requiere cambiar una pieza del kit de herramientas.",
                         estado="recibida"))
        db.flush()

        base = now()
        for index, (text, expected_intent, escalated, route) in enumerate(SCENARIOS):
            contact = contacts[index % len(contacts)]
            channel = CHANNELS[index % len(CHANNELS)]
            created = base - timedelta(days=(index % 7), hours=(index % 5) + 1)
            conversation = Conversation(
                contact_id=contact.id, channel=channel,
                status="escalada" if escalated else ("cerrada" if index % 3 == 0 else "abierta"),
                created_at=created, updated_at=created,
                satisfaction=(4 if index % 3 == 0 else None),
            )
            db.add(conversation)
            db.flush()

            classification = heuristic_classify(text)
            inbound = Message(
                conversation_id=conversation.id, external_id=f"demo-{index}",
                direction="entrante", sender="cliente", channel=channel, text=text,
                intent=classification["intent"] or expected_intent,
                category=classification["category"], priority=classification["priority"],
                confidence=classification["confidence"], created_at=created,
            )
            db.add(inbound)
            db.flush()
            db.add(ActionLog(conversation_id=conversation.id, message_id=inbound.id,
                             agent="clasificador", action="clasificar_mensaje",
                             payload={"texto": text}, result=classification, created_at=created))

            reply = (
                "Entiendo tu situación. Un agente humano revisará el caso y te responderá en breve."
                if escalated else REPLIES.get(route, REPLIES["soporte"])
            )
            outbound = Message(
                conversation_id=conversation.id, direction="saliente",
                sender="ia", channel=channel, text=reply,
                created_at=created + timedelta(minutes=2 + index % 4),
            )
            db.add(outbound)
            db.flush()

            if escalated:
                ticket = Ticket(
                    conversation_id=conversation.id,
                    reason=f"{classification['intent']}: {text[:180]}",
                    status="pendiente" if index % 2 else "resuelto",
                    created_at=created,
                    resolved_at=created + timedelta(hours=1) if index % 2 == 0 else None,
                )
                db.add(ticket)
                db.flush()
                db.add(ActionLog(conversation_id=conversation.id, message_id=inbound.id,
                                 agent="orquestador", action="derivar_a_humano",
                                 payload={"intencion": classification["intent"]},
                                 result={"ticket_id": ticket.id}, created_at=created))
            elif route in AUDIT_ACTIONS:
                agent_name, action_name = AUDIT_ACTIONS[route]
                db.add(ActionLog(conversation_id=conversation.id, message_id=inbound.id,
                                 agent=agent_name, action=action_name,
                                 payload={"texto": text}, result={"origen": "demo"}, created_at=created))

        db.commit()
        return True
    finally:
        if own_session:
            db.close()


def initialize() -> None:
    init_db()
    seed_if_empty()
