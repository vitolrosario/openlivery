# Appointments (fork)

> Leer en español: [booking.md](../es/booking.md)

This fork lets each client take appointments. The client's agents check free times, book, find and cancel appointments in conversation, on every channel. The agency and the client's portal see and manage the same agenda. No external calendar is involved: services, hours and appointments live in OpenLivery's database.

## What a business configures

- **Services:** name, description, duration (5 minutes to 12 hours), an optional price and currency, and whether it can be booked. A client can have up to 100.
- **Hours:** open ranges per weekday in the business's clock, up to 4 per day. Two ranges make a break, and a day with no range is closed.
- **Closed days:** holidays and days off. Nothing can be booked on them.
- **Settings:**
  - *Start times every* N minutes (5 to 120, default 30).
  - *Minimum notice* (default 60 minutes).
  - *Book up to* N days ahead (default 30).
  - *Appointments at the same time* (default 1), for chairs, rooms or people who attend at once.

Times are in the client's timezone, set on the client's **Details** tab. A client left on UTC gets a warning on the Appointments screen.

## How free times are computed

Nothing is precomputed. For a day and a service, the open ranges are sliced every *start times every* minutes. A start is kept when the whole service fits inside the range, it is past the minimum notice, the day is within the booking window and not closed, and fewer confirmed appointments overlap it than *appointments at the same time*. Appointments of any service count toward that limit.

A booking locks the client's settings row while it checks and inserts. Two customers asking for the last free seat at once cannot both get it.

## Who manages it

- **The agency**, from the client page, on the **Appointments** tab.
- **The client**, from their portal, under **Appointments** in the main menu. Everyone signed in sees the agenda and can book, move and cancel appointments, the same way they work the inbox. Services, hours, closed days and settings show only to roles holding `booking.manage`, which portal admins hold. The API enforces the same split.

## The agenda

The agenda has four views. Each browser remembers the last one used, and phones start on the list.

- **Month:** the month as a grid, with up to three appointments per day and "+N more". Closed days are striped. Clicking a day opens it in the day view.
- **Week:** a time grid from Monday to Sunday, with one block per appointment sized to its duration and overlapping appointments side by side. Open hours are white, and a red line marks the current time. Clicking an empty time starts a new appointment there. On a phone the week scrolls sideways.
- **Day:** the same grid for one day, next to a **Free times** panel. Pick a service and click a free time to book it.
- **List:** the next 30 days, grouped by day.

Clicking an appointment shows when it is, the phone, its reference and who booked it, and lets you edit its notes, change its time or cancel it. The agenda refreshes every 30 seconds, so the agent's bookings appear on their own.

Staff can book a time outside the hours, for example a favor for a regular customer, but never into a slot that is already full. The agent only books times the availability check offers.

## How the agent uses it

When an agent's client has at least one bookable service, the agent gets four built-in tools:

- `check_availability(service, date)` returns free times for the day, or the next days with room. Times are in the business's clock, together with today's date there.
- `book_appointment(service, start, customer_name, customer_phone, notes)` books one of the offered times and returns a 6-character reference.
- `find_appointments()` lists the upcoming appointments of the person writing in the chat.
- `cancel_appointment(reference)` cancels one of them, by its reference.

### Whose appointments a chat can manage

A customer can only find and cancel their own appointments. Who they are comes from the conversation, never from a phone or name they type:

- **WhatsApp and phone calls:** the number the channel itself carries. Appointments booked with that number are theirs, wherever they were booked, including by staff.
- **Every channel:** appointments booked in the same chat, or for the same contact.
- **Anything else** is refused. Saying "my number is 809…" with someone else's number finds nothing, and a reference that belongs to someone else does not cancel.

An appointment booked from a chat is linked to that chat and its contact. On WhatsApp it takes the chat's number unless the customer gives another one, for example when booking for a relative, and it stays theirs to manage either way.

The **playground** is the exception. Staff rehearse as any customer there, so the phone passed to the tools is taken at its word.

Phones match however they are written ("809-555-1234" and "18095551234" are the same number).

The rules ride in the tool descriptions, in the agent's prompt language. They tell the agent never to invent or offer a time the check did not return, never to say an appointment is booked before the tool succeeds, and to confirm the service, day, time and reference afterwards. To change an appointment, the agent books the new time and then cancels the old one.

Keep the agent's own instructions consistent with the hours set here. If the instructions say "Monday to Friday, 9 to 5" while the hours include Saturday, the agent may repeat the instructions to the customer.

### Turning it off for one agent

The agent editor's **Knowledge** tab has a **Book appointments** switch, on by default. When it is off, that agent gets no booking tools.

## Not included yet

- Reminders before the appointment. The follow-ups and WhatsApp templates are where they would go.
- Notifying the business of each new booking.
- Staff with their own calendars (who attends whom). *Appointments at the same time* covers interchangeable seats only.
- Syncing with Google Calendar or Outlook.

## API

Agency door, authenticated as agency staff, under `/api/clients/{client_id}/booking`. Portal door, the same routes under `/api/portal/{slug}/booking`.

- `GET`/`PUT .../settings`
- `GET`/`POST .../services`, `PATCH`/`DELETE .../services/{service_id}`
- `GET`/`PUT .../hours`, with body `{"ranges": [{"weekday": 0, "start_time": "09:00", "end_time": "13:00"}]}`. `weekday` 0 is Monday.
- `GET`/`POST .../closures`, `DELETE .../closures/{closure_id}`
- `GET .../availability?service_id=&date=YYYY-MM-DD`
- `GET .../appointments?from=YYYY-MM-DD&to=YYYY-MM-DD&include_cancelled=false` (at most three months)
- `POST .../appointments`, with body `{"service_id": ..., "start": "YYYY-MM-DDTHH:MM", "customer_name": ..., "customer_phone": ..., "notes": ...}`
- `PATCH .../appointments/{appointment_id}`, to change `start`, the name, phone or notes, or `{"status": "cancelled"}`

Times sent and returned as `start`, `start_local` and `end_local` are the business's local clock. `start_at` and `end_at` are the UTC instants.

`GET`/`PUT /api/agents/{agent_id}/booking/settings`, with body `{"booking_enabled": true}`.

## Database

The tables are `booking_settings`, `booking_services`, `booking_hours`, `booking_closures`, `appointments` and `agent_booking_settings`. They are created by `p0002_booking` in the fork's migration environment (`apps/api/migrations/products/`), which the container applies after the core migrations.
