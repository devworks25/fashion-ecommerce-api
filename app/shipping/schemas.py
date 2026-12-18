"""Pydantic models for shipping methods, quotes, shipments and tracking."""

from enum import Enum

from pydantic import BaseModel, Field


class ShippingMethod(str, Enum):
    """Delivery speeds the store offers."""

    STANDARD = "STANDARD"
    EXPRESS = "EXPRESS"


class ShipmentStatus(str, Enum):
    """Life cycle of a shipment."""

    LABEL_CREATED = "LABEL_CREATED"
    IN_TRANSIT = "IN_TRANSIT"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    FAILED_DELIVERY = "FAILED_DELIVERY"
    DELIVERED = "DELIVERED"
    RETURNED = "RETURNED"


class ShippingOption(BaseModel):
    """Price and delivery estimate of one shipping method."""

    method: ShippingMethod
    name: str
    description: str
    fee: float
    currency: str
    is_free: bool
    estimated_days: int
    estimated_delivery_date: str = Field(description="Estimated delivery date (YYYY-MM-DD) if ordered today.")


class ShippingQuoteResponse(BaseModel):
    """All shipping options for an order subtotal."""

    subtotal: float
    currency: str
    free_shipping_threshold: float
    options: list[ShippingOption]


class ShipmentCreate(BaseModel):
    """Admin request to ship a confirmed order."""

    order_id: str
    carrier: str | None = Field(default=None, max_length=60, description="Defaults to the store carrier.")
    tracking_number: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9-]{6,40}$",
        description="Carrier tracking number. Made automatically when left empty.",
    )
    location: str | None = Field(default=None, max_length=120, examples=["Pune Warehouse"])


class TrackingEventCreate(BaseModel):
    """Admin or carrier update on where the shipment is."""

    status: ShipmentStatus
    location: str | None = Field(default=None, max_length=120, examples=["Mumbai Hub"])
    description: str | None = Field(default=None, max_length=300)


class TrackingEvent(BaseModel):
    """One step in the shipment history."""

    status: ShipmentStatus
    location: str | None = None
    description: str
    occurred_at: str


class ShipmentResponse(BaseModel):
    """A shipment with its full tracking history."""

    shipment_id: str
    order_id: str
    customer_id: str
    carrier: str
    tracking_number: str
    shipping_method: ShippingMethod
    shipment_status: ShipmentStatus
    estimated_delivery_date: str | None = None
    shipping_address: dict
    events: list[TrackingEvent]
    shipped_at: str
    delivered_at: str | None = None
    created_at: str
    updated_at: str


class ShipmentListResponse(BaseModel):
    """A page of shipments."""

    items: list[ShipmentResponse]
    next_token: str | None = None


class PublicTrackingResponse(BaseModel):
    """Tracking info anyone with the tracking number can see. No personal details."""

    tracking_number: str
    carrier: str
    shipping_method: ShippingMethod
    shipment_status: ShipmentStatus
    destination_city: str | None = None
    estimated_delivery_date: str | None = None
    delivered_at: str | None = None
    events: list[TrackingEvent]
