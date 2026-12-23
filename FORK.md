# Fork notes

This repository is a fork of [sarrazola/openlivery](https://github.com/sarrazola/openlivery). It adds two features. Both are scoped per client, the agents use them in conversation, and clients manage them from their portal:

- a **product catalog** (see [docs/en/products.md](docs/en/products.md));
- **appointments** (see [docs/en/booking.md](docs/en/booking.md)).

The fork keeps its changes to upstream files as small as possible, so that upstream `main` can be merged often and any conflicts stay in a few known lines. Each fork line inside an upstream file carries the marker `fork: products` or `fork: booking`. Everything else lives in files that upstream does not have.

## Syncing with upstream

```bash
git remote add upstream https://github.com/sarrazola/openlivery.git   # once per clone
git config core.hooksPath .githooks                                    # once per clone
git fetch upstream
git checkout main
git checkout -b sync/upstream-$(date +%Y%m%d)
git merge upstream/main
```

If the merge conflicts:

1. Conflicts can only involve the lines listed in the table below. Take upstream's version of the file, then add each `fork: products` and `fork: booking` line back at the same anchor. If upstream moved or renamed the anchor, put the line where it now belongs.
2. Never modify upstream code beyond those lines to make a merge work. If a hook point disappears (for example `run_completion` stops building `specs`), find the new place where every reply's tools are assembled and add the one line there.
3. Never add fork migrations to `apps/api/migrations/versions/`. Product and booking migrations belong in `apps/api/migrations/products/versions/`, which is the fork's single migration chain.

Then verify, from `apps/api`:

```bash
grep -rnE "fork: (products|booking)" --include=*.py --include=*.tsx --include=Dockerfile --include=Makefile ../..   # every hook point is still there
pytest -q tests/test_products.py tests/test_booking.py tests/test_portal_roles.py tests/test_migration_conventions.py
pytest -q                                                    # the whole suite
alembic heads                                                # exactly one upstream head
alembic -c migrations/products/alembic.ini heads              # exactly one fork head
```

From `apps/web`, run `npx tsc --noEmit`, `npm run lint` and `npm run build`. Then push the branch and open a pull request into `main`.

## Upstream files the fork touches

| File | Change |
| --- | --- |
| `apps/api/app/main.py` | Imports `routers.products` and `routers.booking`, and registers their `router` and `portal_router`. |
| `apps/api/app/portal_permissions.py` | Adds `PRODUCTS_MANAGE = "products.manage"` and `BOOKING_MANAGE = "booking.manage"`. Admins get them through `PERMISSIONS`. |
| `apps/api/app/services/tools/runner.py` | Two imports, plus `specs += build_product_specs(db, agent)` and `specs += build_booking_specs(db, agent)` in `run_completion`. |
| `apps/api/Dockerfile` | The start command also runs the products migration environment. |
| `Makefile` | `make migrate` also runs the products migration environment. |
| `apps/web/app/clients/[id]/[[...section]]/page.tsx` | Imports, the `products` and `booking` tab ids, their tab entries and tab bodies. |
| `apps/web/app/portal/[slug]/settings.tsx` | Imports, the `products` tab (shown with `products.manage`) and its body. |
| `apps/web/app/portal/[slug]/[[...section]]/page.tsx` | One import, `"booking"` in `PortalView` and `PORTAL_VIEWS`, and three inline insertions in the long JSX line: `<PortalBookingNav …/>` after the Contacts link, `view === "booking" ? <PortalBookingNav.Title /> :` at the start of the header title, and `view === "booking" ? <PortalBookingView …/> :` before the settings branch. That line is the one upstream edits most often: when it conflicts, take upstream's line and re-insert the three snippets. |
| `apps/web/app/agents/[id]/[[...section]]/page.tsx` | Imports, and `AgentProductsToggle` and `AgentBookingToggle` in the Knowledge tab. |

## Fork-only files

| Path | What it is |
| --- | --- |
| `apps/api/app/models_products.py` | The catalog tables. No relationship is declared on upstream models; the foreign keys cascade. |
| `apps/api/app/services/products.py` | Catalog logic, validation, search. |
| `apps/api/app/services/product_tools.py` | `search_products` and `send_product_photo`. |
| `apps/api/app/routers/products.py` | Agency and portal routes, and their schemas. |
| `apps/api/app/models_booking.py` | The appointments tables. |
| `apps/api/app/services/booking.py` | Services, hours, closed days, availability and appointments. |
| `apps/api/app/services/booking_tools.py` | `check_availability`, `book_appointment`, `find_appointments` and `cancel_appointment`. |
| `apps/api/app/routers/booking.py` | Agency and portal routes, and their schemas. |
| `apps/api/migrations/products/` | The fork's Alembic environment (catalog and appointments), version table `alembic_version_products`. |
| `apps/api/tests/test_products.py`, `apps/api/tests/test_booking.py` | Tests. |
| `apps/web/components/products/` | `ProductCatalog`, `AgentProductsToggle`, types and styles. |
| `apps/web/components/booking/` | `BookingManager`, the agenda and calendar views, the portal menu entry, `AgentBookingToggle`, types and styles. |
| `apps/web/lib/products/i18n.ts`, `apps/web/lib/booking/i18n.ts` | English and Spanish UI copy, kept out of `lib/i18n/dicts`. |
| `docs/en/products.md`, `docs/es/products.md`, `docs/en/booking.md`, `docs/es/booking.md` | Feature docs. |
| `FORK.md` | This file. |

## Why the fork's migrations are separate

Upstream keeps one migration chain and a test (`tests/test_migration_conventions.py`) requires a single head. A product migration in that chain would have to be rebased every time upstream adds one. The fork therefore has its own Alembic environment and version table, shared by the catalog and appointments. Its migrations only create fork tables, which reference `clients` and `agents`, so they run after upstream's.

## Known couplings

- `routers/products.py` imports `_portal_client` and `require_permission` from `routers/portal.py`. If upstream renames them, the app fails on import with a clear error, not a merge conflict. Point the import at the new names.
- `services/products.py` reuses `media_library.normalize_upload`, `guess_mime`, `IMAGE_MIMES` and `MAX_IMAGE_UPLOAD_BYTES`.
- `services/product_tools.py` uses `ToolSpec` (built-in tool handlers) and `ToolFile`, the same mechanism as `send_file`.
- `services/booking_tools.py` finds the conversation being answered in the SQLAlchemy session the reply runs in, because `run_completion` is not given it. Every reply path loads the conversation there first. If upstream stops doing that, the tools fail closed: customers can book but not find or cancel. `tests/test_booking.py::test_a_real_whatsapp_reply_sees_the_chats_number` catches it.
