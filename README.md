# Fashion Store API

Production-ready e-commerce backend for a fashion store, built with **FastAPI**, **AWS DynamoDB** (boto3),
**Okta Authorization Code + PKCE** login, and an **MCP server** so AI agents can run every store action.

- 50 REST endpoints under `/api/v1/<domain>`, each with its own Swagger tag
- 8 DynamoDB tables with GSIs and LSIs
- Store rules (currency, shipping fees, delivery days, cart limit) live in the `store_config` table and are changed through the API, not env
- Shipping module: Standard/Express rates, shipments, tracking events; order status follows the shipment
- Checkout is a single DynamoDB transaction: **stock deduct + cart clear + order create** are all-or-nothing,
  with conditional writes so stock can never go below zero
- 26 MCP tools that reuse the same domain services as the REST API

---

## Project structure

```text
app/
  main.py            FastAPI app, routers, OpenAPI tags, MCP mount
  core/              config.py (settings), database.py (boto3 + helpers), exceptions.py (error handlers)
  auth/              Okta PKCE login, JWKS token verification, get_current_customer / require_admin
  category/          router.py, service.py, repository.py, schemas.py
  product/           ... same 4 files per domain
  customer/
  cart/
  inventory/
  order/
  shipping/          rates, delivery estimates, shipments, tracking
  store_config/      store rules in DynamoDB, cached reads, admin updates
  mcp/               server.py (FastMCP setup), tools/ (one module per domain), resources.py, prompts.py
scripts/             create_tables.py, seed_data.py
tests/               test_auth.py, test_product.py, test_order.py, test_shipping.py, test_store_config.py, test_mcp.py (moto mocked DynamoDB)
postman/             Postman collection + local environment
```

Layering is strict: **router → service → repository**. Routers only handle HTTP, services hold business rules,
repositories are the only code that talks to DynamoDB.

---

## DynamoDB design (multi-table)

All tables use on-demand billing. Names are `<TABLE_PREFIX>-<name>`.

| Table | Partition key | Sort key | Indexes | Main access patterns |
|---|---|---|---|---|
| `categories` | `category_id` | – | GSI `slug-index` (slug) | get by id, get by slug |
| `products` | `product_id` | – | GSI `category-price-index` (category_id, price)<br>GSI `category-created-index` (category_id, created_at) | products in a category sorted by price or newest; size/color/brand/text filters |
| `customers` | `customer_id` (Okta user id) | – | GSI `email-index` (email) | profile by Okta id, unique email check |
| `cart` | `customer_id` | `sku` | – | one row per cart line, whole cart in one query |
| `orders` | `customer_id` | `order_id` | LSI `order-date-index` (order_date)<br>LSI `order-status-index` (order_status)<br>GSI `order-id-index` (order_id) | order history newest first, orders by status, admin lookup by id |
| `inventory` | `sku` | – | GSI `product-index` (product_id) | stock per SKU, stock for all variants of a product |
| `shipments` | `shipment_id` | – | GSI `order-index` (order_id)<br>GSI `tracking-index` (tracking_number)<br>GSI `status-index` (shipment_status, created_at) | shipment of an order, public tracking, admin work queue by status |
| `store-config` | `config_id` | – | – | one `store_rules` item with a `version` number (optimistic locking) |

Why GSIs on Products instead of LSIs: an LSI must share the table's partition key. Products are keyed by
`product_id`, so "by category, sorted by price" needs a GSI. Orders are keyed by `customer_id`, which is exactly
what order history needs, so LSIs fit there (and give strongly consistent reads).

**Overselling protection:** stock is deducted with
`ConditionExpression: quantity_available >= :quantity` inside `TransactWriteItems`. If any SKU is short, or the
cart changed, the whole checkout is rolled back and the API returns `409 out_of_stock`.

---

## Auth: Okta Authorization Code + PKCE

| Step | Endpoint | What happens |
|---|---|---|
| 1 | `GET /api/v1/auth/login` (`?redirect=true` for browsers) | Creates `code_verifier` + S256 `code_challenge`, stores verifier and `state` in a short-lived HttpOnly cookie, returns the Okta authorize URL |
| 2 | Okta | User signs in, Okta redirects to `OKTA_REDIRECT_URI` |
| 3 | `GET /api/v1/auth/callback` | Checks `state`, exchanges `code` + `code_verifier` for tokens |
| alt | `POST /api/v1/auth/token` | For native/mobile apps that run PKCE themselves: send `code` + `code_verifier` |
| – | `POST /api/v1/auth/refresh` | New tokens from a refresh token |

Protected routes use `Authorization: Bearer <access_token>`. Tokens are verified locally against Okta's JWKS
(signature, `exp`, `iss`, `aud`); keys are cached and re-fetched on key rotation. The customer id is the token's
`uid` claim (Okta user id), falling back to `sub`.

### Scopes

| Access | Needs | Used by |
|---|---|---|
| Public | nothing | catalog, stock, quotes, tracking, store rules (read) |
| Any valid token | – | `GET /api/v1/auth/me` |
| Customer | `fashion.customer` scope | cart, profile, addresses, checkout, my orders, my shipments |
| Admin | `fashion.admin` scope **and** the `FashionStoreAdmins` group | catalog/stock writes, shipping, order status, store rules (write) |

A missing scope returns `403` with `"code": "insufficient_scope"`, the required scope in `details`, and a
`WWW-Authenticate: Bearer error="insufficient_scope"` header. MCP tools apply the same checks.
`/api/v1/auth/login` asks for `OKTA_SCOPES`; `/api/v1/auth/login?admin=true` also asks for `fashion.admin`.
Scope names are configurable (`OKTA_CUSTOMER_SCOPE`, `OKTA_ADMIN_SCOPE`).

### Okta setup

1. **Account:** sign up for the free Integrator plan at https://developer.okta.com/signup/.
2. **App:** Applications → **Create App Integration** → OIDC → **Native Application**.
   Grant types: Authorization Code + Refresh Token. Sign-in redirect URIs:
   `http://localhost:8000/api/v1/auth/callback` and `https://oauth.pstmn.io/v1/callback` (Postman).
   Client authentication: None (PKCE). Copy the **Client ID** into `OKTA_CLIENT_ID`.
3. **Authorization server:** Security → API → **Add Authorization Server**, name `Fashion Store`,
   audience `api://fashion-store`. Copy its **Issuer** into `OKTA_ISSUER`.
4. **Scopes:** on that server's Scopes tab add `fashion.customer` and `fashion.admin`.
5. **Groups claim:** Claims tab → add `groups`, include in **Access Token**, value type Groups,
   filter matches regex `.*`. Create the group `FashionStoreAdmins` and add admin users.
6. **Access policy:** Access Policies tab → policy for the Fashion Store API app → rule with
   Authorization Code + Refresh Token grants, any user assigned the app, any scopes.

---

## Run locally

### Option A: Docker Compose (DynamoDB Local + API)

```bash
cp .env.example .env          # fill in the OKTA_* values
docker compose up --build
```

This starts DynamoDB Local, runs `create_tables` + `seed_data` once, then starts the API.

- Swagger UI: http://localhost:8000/docs
- MCP endpoint: http://localhost:8000/mcp/

### Option B: Python virtual environment

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
docker run -d -p 8001:8000 amazon/dynamodb-local      # or point to real AWS
python -m scripts.create_tables
python -m scripts.seed_data
uvicorn app.main:app --reload
```

Seed data: 5 categories (Men, Women, Kids, Footwear, Accessories), 12 products with size/color variants and
stock, and 2 sample customers with addresses.

### Postman

Import `postman/Fashion-Store-API.postman_collection.json` and `postman/Fashion-Store-Local.postman_environment.json`,
set `access_token` (customer scope) and `admin_access_token` (admin scope + group), then run the folders in order. Ids are saved automatically.

### Tests

```bash
pytest
```

51 tests run against moto's mocked DynamoDB and cover PKCE, JWT verification, admin access, filtering,
pagination, checkout, overselling (including a race after the stock check), cancellation, shipping rates,
shipments, tracking, returns, store rules, scopes and MCP tools.

---

## API endpoint map

Auth legend: **Public** = no token, **Customer** = token with `fashion.customer`, **Admin** = token with `fashion.admin` and the admin group.

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/v1/auth/login` | Public | Start Okta PKCE login (`?admin=true` adds the admin scope) |
| GET | `/api/v1/auth/callback` | Public | Okta redirect, exchanges code for tokens |
| POST | `/api/v1/auth/token` | Public | Exchange code + verifier (native apps) |
| POST | `/api/v1/auth/refresh` | Public | Refresh tokens |
| GET | `/api/v1/auth/me` | Any token | Identity and scopes from the token |
| GET | `/api/v1/store-config` | Public | Current store rules |
| PATCH | `/api/v1/store-config` | Admin | Change store rules (send `expected_version` to avoid lost updates) |
| GET | `/api/v1/categories` | Public | List categories |
| GET | `/api/v1/categories/slug/{slug}` | Public | Get category by slug |
| GET | `/api/v1/categories/{category_id}` | Public | Get category |
| POST | `/api/v1/categories` | Admin | Create category |
| PATCH | `/api/v1/categories/{category_id}` | Admin | Update category |
| DELETE | `/api/v1/categories/{category_id}` | Admin | Delete category (only if empty) |
| GET | `/api/v1/products` | Public | List/filter/search: `category_id`, `size`, `color`, `brand`, `min_price`, `max_price`, `search`, `sort_by`, `sort_direction`, `limit`, `next_token` |
| GET | `/api/v1/products/{product_id}` | Public | Get product with variants |
| POST | `/api/v1/products` | Admin | Create product + stock per variant |
| PATCH | `/api/v1/products/{product_id}` | Admin | Update product |
| POST | `/api/v1/products/{product_id}/variants` | Admin | Add size/color variant |
| DELETE | `/api/v1/products/{product_id}` | Admin | Delete product + its stock |
| POST | `/api/v1/customers/me` | Customer | Create my profile |
| GET | `/api/v1/customers/me` | Customer | Get my profile |
| PATCH | `/api/v1/customers/me` | Customer | Update my profile |
| GET | `/api/v1/customers/me/addresses` | Customer | List my addresses |
| POST | `/api/v1/customers/me/addresses` | Customer | Add address |
| PATCH | `/api/v1/customers/me/addresses/{address_id}` | Customer | Update address |
| DELETE | `/api/v1/customers/me/addresses/{address_id}` | Customer | Delete address |
| GET | `/api/v1/customers/{customer_id}` | Admin | Get any customer |
| GET | `/api/v1/cart` | Customer | View cart (live prices + stock) |
| POST | `/api/v1/cart/items` | Customer | Add item (product_id, sku, quantity) |
| PATCH | `/api/v1/cart/items/{sku}` | Customer | Change quantity |
| DELETE | `/api/v1/cart/items/{sku}` | Customer | Remove item |
| DELETE | `/api/v1/cart` | Customer | Empty cart |
| POST | `/api/v1/inventory/check` | Public | Check stock for many SKUs |
| GET | `/api/v1/inventory/product/{product_id}` | Public | Stock for all variants |
| GET | `/api/v1/inventory/{sku}` | Public | Stock for one SKU |
| POST | `/api/v1/inventory/{sku}/restock` | Admin | Add stock |
| PUT | `/api/v1/inventory/{sku}` | Admin | Set exact stock |
| POST | `/api/v1/orders/checkout` | Customer | Place order from cart |
| GET | `/api/v1/orders` | Customer | My orders, newest first (`status` filter) |
| GET | `/api/v1/orders/{order_id}` | Customer | Get my order |
| POST | `/api/v1/orders/{order_id}/cancel` | Customer | Cancel (PENDING/CONFIRMED) and restock |
| GET | `/api/v1/orders/admin/{order_id}` | Admin | Get any order |
| PATCH | `/api/v1/orders/admin/{order_id}/status` | Admin | Confirm or cancel (shipping statuses come from the shipping module) |
| GET | `/api/v1/shipping/quote?subtotal=` | Public | Fee and delivery date for every method |
| GET | `/api/v1/shipping/quote/cart` | Customer | Shipping options for my cart |
| GET | `/api/v1/shipping/track/{tracking_number}` | Public | Track a shipment (no personal data) |
| GET | `/api/v1/shipping/orders/{order_id}` | Customer | Shipment and history of my order |
| POST | `/api/v1/shipping/shipments` | Admin | Ship a CONFIRMED order → order SHIPPED |
| GET | `/api/v1/shipping/shipments?status=` | Admin | Shipments by status, oldest first |
| GET | `/api/v1/shipping/shipments/{shipment_id}` | Admin | Get shipment |
| POST | `/api/v1/shipping/shipments/{shipment_id}/events` | Admin | Tracking update; DELIVERED/RETURNED also update the order |
| GET | `/health` | Public | Health check |

Errors always use one shape:

```json
{"error": {"code": "out_of_stock", "message": "Some items do not have enough stock.", "details": {}}}
```

### Checkout example

```bash
TOKEN="<okta access token>"
curl -X POST localhost:8000/api/v1/cart/items -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"product_id": "<id>", "sku": "<sku>", "quantity": 1}'
curl -X POST localhost:8000/api/v1/orders/checkout -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"notes": "Gift wrap please"}'
```

Without `address_id` or `shipping_address`, checkout uses the customer's default saved address.
Send `"shipping_method": "EXPRESS"` for express delivery (default `STANDARD`).

### Shipping

| Method | Fee | Delivery |
|---|---|---|
| `STANDARD` | `shipping_fee`, free from `free_shipping_threshold` | `standard_delivery_days` working days |
| `EXPRESS` | `express_shipping_fee` (always) | `express_delivery_days` working days |

These values are store rules (see below), not env variables.

Working days skip Sundays. Order and shipment status move together in one transaction:

```text
Order:     CONFIRMED ──ship──▶ SHIPPED ──────────────────────────▶ DELIVERED
                                       └─(failed delivery → returned)─▶ RETURNED (stock put back)
Shipment:  LABEL_CREATED → IN_TRANSIT → OUT_FOR_DELIVERY → DELIVERED
                                           ↘ FAILED_DELIVERY → OUT_FOR_DELIVERY | RETURNED
```

---

## Gateway (MCP login)

The gateway on port 8000 is the only public entry point. MCP requests need an Okta login; REST requests are
passed to the app, which checks them as before. Keep the app private.
For MCP the gateway also refuses unknown browser origins and allows 120 requests a minute per client
address. Calling an admin tool makes the client log in again for the admin scope.

Claude Desktop needs only this, and opens the Okta sign-in page itself:

```json
"fashion-store": { "command": "npx", "args": ["mcp-remote", "http://localhost:8000/mcp/"] }
```

Without Docker, run `uvicorn app.main:app --port 8002` and `uvicorn gateway.main:app --port 8000`.

---

## MCP server

The MCP server is mounted in the same app at **`/mcp/`** (streamable HTTP). Tools call the same service
functions as the REST routes, so the business rules are identical.

| Tool | Auth |
|---|---|
| `list_categories`, `list_products`, `search_products`, `get_product`, `check_product_stock` | Public |
| `view_cart`, `add_to_cart`, `update_cart_item`, `remove_from_cart` | Customer |
| `get_my_profile`, `create_my_profile`, `add_shipping_address` | Customer |
| `checkout`, `list_my_orders`, `get_my_order`, `cancel_my_order` | Customer |
| `get_shipping_options`, `get_my_order_shipment` | Customer |
| `track_shipment`, `get_store_rules` | Public |
| `admin_create_category`, `admin_create_product`, `admin_restock`, `admin_update_order_status`, `admin_create_shipment`, `admin_add_tracking_event`, `admin_update_store_rules` | Admin |

Customer and admin tools read the Okta token from the MCP request's `Authorization: Bearer` header and
need the same scopes as the REST API.

Through the gateway every MCP request needs a login. Set `GATEWAY_MCP_REQUIRE_LOGIN=false` to make the
public tools work without one (desktop clients then never start the login by themselves).

`checkout` and `cancel_my_order` ask the user directly when the client supports elicitation. An order is then placed
only if the items, prices, total and address still match what the user was asked about. Other clients need
`confirmed=true`, which the model sends after asking the user.

| Resource | Auth |
|---|---|
| `store://rules`, `store://categories`, `store://products/{product_id}` | Public |
| `store://orders/{order_id}` | Customer |

Prompts: `find_outfit`, `review_and_checkout`, `track_my_order`.

**Claude Code:**

```bash
claude mcp add --transport http fashion-store http://localhost:8000/mcp/ \
  --header "Authorization: Bearer <okta access token>"
```

**Claude Desktop** (via `mcp-remote`):

```json
{
  "mcpServers": {
    "fashion-store": {
      "command": "npx",
      "args": ["mcp-remote", "http://localhost:8000/mcp/", "--header", "Authorization: Bearer ${OKTA_TOKEN}"],
      "env": {"OKTA_TOKEN": "<okta access token>"}
    }
  }
}
```

**stdio** (no HTTP): `MCP_ACCESS_TOKEN=<token> python -m app.mcp.server`

---

## Configuration

### Environment (infrastructure only)

| Variable | Default | Purpose |
|---|---|---|
| `AWS_REGION` | `ap-south-1` | DynamoDB region |
| `DYNAMODB_ENDPOINT_URL` | empty | Set for DynamoDB Local; leave empty on AWS |
| `TABLE_PREFIX` | `fashion` | Table name prefix (e.g. per environment) |
| `OKTA_ISSUER` / `OKTA_CLIENT_ID` | – | Okta authorization server and app |
| `OKTA_AUDIENCE` | `api://fashion-store` | Expected `aud` in access tokens |
| `OKTA_SCOPES` | `openid profile email offline_access fashion.customer` | Scopes asked for at login |
| `OKTA_CUSTOMER_SCOPE` / `OKTA_ADMIN_SCOPE` | `fashion.customer` / `fashion.admin` | Scopes the API requires |
| `OKTA_ADMIN_GROUP` | `FashionStoreAdmins` | Group that unlocks admin routes/tools |
| `STORE_CONFIG_CACHE_SECONDS` | `30` | How long each server caches store rules |

### Store rules (`store_config` table, changed via API)

| Rule | Default | Purpose |
|---|---|---|
| `currency` | `INR` | Currency on prices, carts and new orders |
| `shipping_fee` | `99` | Standard delivery fee |
| `express_shipping_fee` | `199` | Express delivery fee |
| `free_shipping_threshold` | `1999` | Standard delivery is free from this subtotal |
| `standard_delivery_days` / `express_delivery_days` | `5` / `2` | Working days for the estimate (express ≤ standard) |
| `default_carrier` | `Store Logistics` | Carrier when none is given |
| `max_cart_lines` | `40` | Different items per cart (max 49, to fit one checkout transaction) |

```bash
curl localhost:8000/api/v1/store-config
curl -X PATCH localhost:8000/api/v1/store-config -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" -d '{"shipping_fee": 79, "expected_version": 1}'
```

`seed_data` saves the defaults. Until rules are saved, the API uses the same defaults (`version: 0`).
A change applies at once on the server that handled it, and on other servers within
`STORE_CONFIG_CACHE_SECONDS`. Existing orders keep the fees and currency they were placed with.

---

## Production notes

- On AWS, leave `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `DYNAMODB_ENDPOINT_URL` empty and give the
  task/role IAM access to the eight tables and their indexes (`dynamodb:*Item`, `Query`, `Scan`,
  `BatchGetItem`, `BatchWriteItem`, `TransactWriteItems`).
- Set `PKCE_COOKIE_SECURE=true` and serve over HTTPS.
- Product search without `category_id` uses a filtered Scan. That is fine for a small or medium catalog; for a
  large catalog, add OpenSearch for full-text search.
- Payment is out of scope: orders are created as `CONFIRMED`. Add a payment step by creating orders as
  `PENDING` and confirming them from your payment webhook.
