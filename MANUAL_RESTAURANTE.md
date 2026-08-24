# 📖 Manual de Operaciones y Guía del Restaurante – Bot Las Rondas

¡Bienvenido al Manual de Operaciones del Bot de WhatsApp de **Las Rondas**! Este documento explica cómo funciona el asistente virtual, cómo la gerencia y el personal del restaurante pueden controlarlo directamente desde WhatsApp y cómo configurar la hoja de Google Sheets.

---

## 📲 1. Comandos de Control para el Personal por WhatsApp

El personal autorizados (teléfono registrado en `STAFF_WHATSAPP_RECIPIENT`) puede enviar comandos de texto directamente al bot desde su WhatsApp personal para controlar el restaurante en tiempo real.

### 🔴 Activar Modo Ocupado / Hora Pico (Busy Mode)
Cuando la cocina esté saturada o haya demoras en los envíos:
- **Comando:** Envía `MODO OCUPADO` o `BUSY ON` por WhatsApp.
- **Efecto:** El bot informará automáticamente a los nuevos clientes que hay un tiempo estimado de entrega/preparación mayor (ej. 60 minutos) antes de tomar su pedido.
- **Respuesta del Bot:** `✅ MODO OCUPADO ACTIVADO. Se informará demoras a los clientes.`

### 🟢 Desactivar Modo Ocupado / Operación Normal
Cuando la cocina vuelva a su ritmo normal:
- **Comando:** Envía `MODO NORMAL` o `BUSY OFF` por WhatsApp.
- **Efecto:** El bot vuelve a los tiempos estándar (30-45 minutos).
- **Respuesta del Bot:** `✅ MODO NORMAL ACTIVADO. El restaurante opera con normalidad.`

### 🛵 C) Asignar Tarifa de Envío a un Pedido de Delivery
- **Comando:** `TARIFA <NÚMERO_PEDIDO> <COSTO>` (ejemplo: `TARIFA 3 9.00`)
- **Efecto:** Asigna la tarifa de envío al pedido (ej. S/ 9.00), calcula el total final, actualiza la hoja de Google Sheets en tiempo real y **envía automáticamente las instrucciones de Yape y el monto final al WhatsApp del cliente**.
- **Respuesta del Bot:** `✅ TARIFA ASIGNADA: Se asignó S/ 9.00 al Pedido #3. Las instrucciones de pago se enviaron al cliente.`

---


## 🔔 2. Alertas Automáticas que Recibe el Restaurante

Cada vez que un cliente realiza una acción en WhatsApp, el teléfono del personal recibe una alerta instantánea:

### 🛵 A) Nuevos Pedidos Confirmados
Cuando un cliente confirma un pedido de Delivery o Recojo:
> 🔔 **¡NUEVO PEDIDO RECIBIDO!** 🍽️  
> 📌 **Pedido:** #ORD-A1B2C3D4  
> 👤 **Cliente:** Juan Pérez  
> 📞 **Teléfono:** +51987654321  
> 🛵 **Tipo:** DELIVERY  
> 🍲 **Platos:** 1x Titanic Cevichero, 2x Chicha Morada 1L  
> 💰 **Total:** S/ 320.00  
> 💳 **Pago:** YAPE  
> Estado: CONFIRMADO

### 💳 B) Recepción de Comprobante de Pago (Yape / Transferencia)
Cuando el cliente envía la foto/captura de su Yape o transferencia:
1. El personal recibe la **imagen original del comprobante** directo en su chat de WhatsApp.
2. El personal recibe un mensaje de texto explicativo:
> 💳 **COMPROBANTE RECIBIDO** 📸  
> Pedido: #ORD-A1B2C3D4  
> Cliente: Juan Pérez (+51987654321)  
> Monto: S/ 320.00  
> Método: YAPE  
> *Por favor verificar el comprobante en su aplicativo bancario.*

### 📋 C) Solicitud de Reservas de Mesas
Cuando un cliente solicita una reserva (ej. Cumpleaños):
> 🚨 **ALERTA RESERVA:** Nueva solicitud de reserva (CEVICHERIA).  
> Cliente: Maria Gomez (+51912345678).  
> Fecha/Hora: 2026-08-30 20:00.  
> Personas: 6. Estado: REQUESTED (Pendiente de revisión).

---

## 📊 3. Guía de Configuración de Google Sheets

Toda la información de pedidos y reservas se guarda automáticamente en tiempo real en una hoja de Google Sheets.

### Paso A: Crear la Hoja en Google Sheets
1. Entra a [Google Sheets](https://sheets.google.com) y crea un nuevo libro en blanco.
2. Renombra la hoja a: **Las Rondas - Registro de Pedidos**
3. Obtén el **Spreadsheet ID** de la URL del navegador:
   - Ejemplo URL: `https://docs.google.com/spreadsheets/d/1a2b3c4d5e6f7g8h9i0j/edit`
   - El **ID** es la parte entre `/d/` y `/edit`: `1a2b3c4d5e6f7g8h9i0j`

### Paso B: Estructura Automática de las Pestañas (Tabs)
No necesitas crear las columnas manualmente. El sistema **crea automáticamente 2 pestañas** con sus encabezados en cuanto recibe el primer registro:

1. **Pestaña `Orders` (Pedidos):**
   - `Order ID` | `Date` | `Customer Name` | `Phone` | `Rubro` | `Items` | `Fulfillment` | `Payment Method` | `Payment Status` | `Total` | `Address` | `Reference` | `Status`

2. **Pestaña `Reservations` (Reservas):**
   - `Reservation ID` | `Customer Name` | `Phone` | `Rubro` | `Date` | `Time` | `Party Size` | `Occasion` | `Status` | `Notes`

---

## 🔑 4. Cómo Obtener la Cuenta de Servicio (`GOOGLE_SERVICE_ACCOUNT_JSON`)

Para conectar la hoja de Google Sheets con el bot:

1. Ingresa a la [Consola de Google Cloud](https://console.cloud.google.com/).
2. Crea un proyecto (ej. `LasRondas-Bot`).
3. Ve a **APIs & Services** $\rightarrow$ **Library** y activa la **Google Sheets API**.
4. Ve a **Credentials** $\rightarrow$ **Create Credentials** $\rightarrow$ **Service Account**.
5. Ponle de nombre `bot-reporting-service` y haz clic en **Create**.
6. Haz clic en la cuenta de servicio creada $\rightarrow$ pestaña **Keys** $\rightarrow$ **Add Key** $\rightarrow$ **Create new key** $\rightarrow$ Elige **JSON**.
7. Se descargará un archivo `.json` a tu computadora.
8. Abre el archivo `.json` con un editor de texto (Bloc de Notas o VSCode) y copia **todo el contenido del texto**.
9. En Render (Variables de Entorno), pega ese texto completo en `GOOGLE_SERVICE_ACCOUNT_JSON`.
10. **¡MUY IMPORTANTE!** Copia el correo de la cuenta de servicio (ejemplo: `bot-reporting-service@lasrondas-bot.iam.gserviceaccount.com`) y **compártele acceso de Editor** a tu hoja de Google Sheets.

---

## ⚙️ Resumen de Variables de Entorno en Render

| Variable | Valor / Ejemplo |
| :--- | :--- |
| `STAFF_WHATSAPP_RECIPIENT` | Número de WhatsApp del dueño/personal (ej. `51987654321`) |
| `GOOGLE_SHEETS_SPREADSHEET_ID` | ID de la hoja de Google Sheets |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Contenido completo en texto del JSON de Google Cloud |

---

¡Tu bot está 100% listo para producción! 🚀
