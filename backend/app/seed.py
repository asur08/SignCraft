"""Idempotent demo data: python -m app.seed. The only file that may name a tenant."""
import io
from datetime import datetime, timedelta
from decimal import Decimal

from PIL import Image, ImageDraw
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from . import create_app
from .db import db, system_scope, tenant_scope
from .engines import merge, pricing
from .models import Job, Payment, RateCardItem, Tenant, User, WhatsAppMessage, WhatsAppSession, utcnow
from .services import enquiries, gst, intake, whatsapp
from .services import jobs as svc
from .services.security import encrypt

NAMES = ["Anjali Menon", "Muhammed Rizwan P. A.", "ലക്ഷ്മി കൃഷ്ണൻ", "Joseph Kurian Tharakan", "Devika Nair",
         "അഭിജിത്ത് എസ്. കുമാർ", "Fathima Zahra", "Venkatanarayanan Subrahmanian Namboothiripad", "Sneha Mary Thomas",
         "ഗൗരി നന്ദന", "Arjun Raj", "Ann Maria Sebastian", "മുഹമ്മദ് ഷിഹാബ്", "Nandana Pillai", "Kevin Antony"]
TEMPLATE = b"""<svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="60mm" viewBox="0 0 120 60">
<rect id="cut" x="1" y="1" width="118" height="58" rx="4" fill="none" stroke="#FF0000" stroke-width="0.2"/>
<rect id="box-name" x="10" y="18" width="100" height="16" fill="none"/>
<text x="60" y="14" font-size="5" text-anchor="middle">Kerala School Arts Festival 2026</text>
<text x="60" y="31" font-size="10" font-weight="bold" text-anchor="middle">{{name}}</text>
<text x="60" y="42" font-size="5.5" text-anchor="middle">{{rank}} Prize, {{category}}</text>
<text x="60" y="52" font-size="4" text-anchor="middle">{{date}}</text></svg>"""


def addon(name, rate, per):
    return {"name": name, "rate": str(rate), "per": per}


FLEX_ADDONS = [addon("eyelets", 5, "piece"), addon("wooden_frame", 18, "sqft"), addon("pasting", 10, "sqft"),
               addon("lamination", 12, "sqft")]


def slabs(a, b, c):
    return [{"min": 1, "max": 10, "rate": str(a)}, {"min": 11, "max": 50, "rate": str(b)},
            {"min": 51, "max": None, "rate": str(c)}]


INSTANT = ("Star Flex", "Acrylic Star Trophy")  # the bot sends these prices by itself
RATES = [
    ("flex_signage", "Normal Flex", "per_sqft", 12, 10, {}, FLEX_ADDONS, 18),
    ("flex_signage", "Star Flex", "per_sqft", 22, 10, {}, FLEX_ADDONS, 18),
    ("flex_signage", "Backlit Flex", "per_sqft", 35, 10, {}, FLEX_ADDONS, 18),
    ("flex_signage", "Vinyl + 3mm Sunboard", "per_sqft", 65, 4, {}, [addon("lamination", 12, "sqft")], 18),
    ("flex_signage", "3D LED ACP Signboard", "custom_quote", 0, 0, {}, [], 18),
    ("trophies_mementos", "Acrylic Star Trophy", "tiered_unit", 0, 0,
     {"6-inch": slabs(280, 230, 190), "8-inch": slabs(350, 290, 240), "10-inch": slabs(450, 380, 320)}, [], 18),
    ("trophies_mementos", "Wooden Memento Plaque", "tiered_unit", 0, 0,
     {"8-inch": slabs(380, 340, 300), "10-inch": slabs(480, 430, 390)}, [addon("gift box", 40, "piece")], 5),
    ("uv_gifts", "UV Printed Ceramic Mug", "tiered_unit", 0, 0, {"11 oz": slabs(220, 180, 150)}, [], 5),
    ("laser_cutting", "Acrylic Laser Cutting", "sheet_laser", 12, 0,
     {"thickness_rates": {"3mm": "900", "5mm": "1500", "8mm": "2600"}}, [], 18),
    ("print_stationery", "Visiting Cards (box of 100)", "tiered_unit", 0, 0,
     {"Matte 300gsm": slabs(250, 220, 190)}, [], 18),
]

JOBS = [
    # phone, customer, company, title, category, machine, qty, total, advance, due hours, status
    ("9847011001", "Suresh Kumar", "Cochin Motors", "Star Flex banner 10 x 4 ft", "flex_signage", "flex_eco", 2, 2077, 0, 3, "new"),
    ("9847011002", "Fr. Mathew Paul", "St. Albert's School", "Arts festival trophies", "trophies_mementos", "laser", 15, 6160, 3000, 26, "proof_sent"),
    ("9847011003", "Reshma Varghese", "Bloom Cafe", "Menu board, vinyl on sunboard", "flex_signage", "flex_eco", 1, 1534, 800, 20, "designing"),
    ("9847011004", "Abdul Rahman", "Rahman Textiles", "Acrylic name board cutting", "laser_cutting", "laser", 1, 4720, 4720, -2, "approved_production"),
    ("9847011005", "Deepa Thomas", "Rotary Club Cochin", "Wooden mementos 8 inch", "trophies_mementos", "uv_print", 25, 8925, 4000, 5, "ready_pickup"),
    ("9847011006", "Nikhil George", "Marine Drive Runners", "Printed mugs", "uv_gifts", "uv_print", 30, 5670, 5670, -24, "delivered"),
]


def _tenant(**kw) -> tuple[Tenant, bool]:
    found = db.scalar(select(Tenant).where(Tenant.slug == kw["slug"]))
    if found:
        return found, False
    t = Tenant(**kw)
    db.add(t)
    db.flush()
    return t, True


def _user(tenant, name, email, role, password="Demo@1234"):
    with system_scope():
        if db.scalar(select(User.id).where(User.email == email)):
            return
        db.add(User(tenant_id=tenant.id, name=name, email=email, role=role,
                    password_hash=generate_password_hash(password)))
        db.flush()


def _bulk_artwork(job):
    rows = [{"name": n, "rank": ("1st", "2nd", "3rd")[i % 3], "category": ("Classical Dance", "ഒപ്പന", "Mime")[i % 3],
             "date": "12 Dec 2026", "serial": str(i + 1)} for i, n in enumerate(NAMES)]
    r = merge.merge(merge.load_template(TEMPLATE, "trophy.svg"), rows, merge.MergeOptions(laser=True))
    svc.add_artwork(job, TEMPLATE, "trophy.svg", proof_source=r.pdf, print_pdf=r.pdf, print_svg=r.svg, bulk_rows=len(rows))


def _approved_artwork(job):
    r = merge.merge(merge.load_template(TEMPLATE, "board.svg"), [{"name": job.title}], merge.MergeOptions())
    art = svc.add_artwork(job, r.pdf, "board.pdf", print_pdf=r.pdf)
    art.approval_status, art.approved_at, art.approved_ip = "approved", utcnow(), "127.0.0.1"
    db.flush()


def _jobs():
    now = datetime.now().astimezone()
    for phone, name, company, title, cat, machine, qty, total, adv, hours, status in JOBS:
        customer = svc.get_or_create_customer(name, phone, company)
        gst = 5 if "ooden" in title or cat == "uv_gifts" else 18
        job = svc.create_job(customer=customer, title=title, category=cat, machine=machine, quantity=qty,
                             total=Decimal(total), due_at=now + timedelta(hours=hours), gst_percent=gst)
        if adv:
            db.add(Payment(job_id=job.id, amount=adv, payment_type="advance" if adv < total else "full",
                           payment_mode="upi_qr", status="captured", paid_at=utcnow()))
            svc.recalc(job)
        if status == "proof_sent":
            _bulk_artwork(job)
        elif status == "approved_production":
            _approved_artwork(job)
            job.status = status
        elif status in ("ready_pickup", "delivered"):
            svc.move_job(job, status)
        else:
            job.status = status


def _logo_photo() -> bytes:
    img = Image.new("RGB", (640, 420), "#F4EFE4")
    d = ImageDraw.Draw(img)
    d.ellipse((220, 60, 420, 260), fill="#7A3E1D")
    d.ellipse((265, 105, 375, 215), fill="#F4EFE4")
    d.rounded_rectangle((120, 300, 520, 350), 25, fill="#7A3E1D")
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _says(phone, name, text, button="", photo=None):
    """One customer message, answered by the real bot."""
    msg = WhatsAppMessage(customer_phone=phone, direction="in", body=text or whatsapp.media_name("image"),
                          kind="image" if photo else "button" if button else "text", status="received", payload_json={})
    db.add(msg)
    db.flush()
    if photo:
        whatsapp.attach(msg, photo, "image/png", "logo.png")
    intake.handle_message(phone, text, name=name, button_id=button, media="image" if photo else "")


def _chats():
    """Sample conversations, estimates and an online enquiry, so no screen of the demo is empty."""
    biju, sr, cafe = "+919847012001", "+919847012002", "+919847012003"
    for text in ("Hi", "Star flex venam 10 x 4 adi", "2", "Saturday 4pm"):
        _says(biju, "Biju Varma", text)
    for text in ("Trophies", "Acrylic star", "8 inch", "40 pcs", "in 6 days"):
        _says(sr, "Sr. Annie, Little Flower School", text)
    _says(sr, "", "Talk to Designer", "talk_designer")
    _says(cafe, "Faisal, Beach Road Cafe", "Can you make mugs with this logo?", photo=_logo_photo())
    _says(cafe, "", "50 pcs")
    items = {i.name: i for i in db.scalars(select(RateCardItem))}
    customer = svc.get_or_create_customer("Leena Jacob", "9847012004", "Jacob & Sons Jewellers")
    charge = gst.charges_gst(whatsapp.current_tenant())
    intake.make_quote(customer, [
        pricing.price_line(items["Backlit Flex"], {"width": "12", "height": "4", "unit": "feet", "quantity": 1,
                                                   "addons": ["wooden_frame"]}, charge),
        pricing.price_line(items["Visiting Cards (box of 100)"], {"quantity": 5}, charge)], "counter")
    enquiries.submit({"name": "Manoj Pillai", "phone": "9847012005", "item_id": items["Vinyl + 3mm Sunboard"].id,
                      "width": "3", "height": "2", "unit": "feet", "quantity": 4,
                      "notes": "Direction boards for our clinic, English and Malayalam"}, None, "127.0.0.1")


def run() -> None:
    mcs, fresh = _tenant(
        name="Maria Creative Signs (MCS Kochi)", slug="mcs-kochi", tagline="Signs, trophies, UV prints and laser cutting",
        owner_name="MCS Owner", email="owner@mcskochi.in", phone="",
        address="Providence Road, Providence Junction, Kacheripady, Kochi, Kerala 682018",
        shop_hours="Mon to Sat, 9:30 am to 7:30 pm", primary_color="#0B6E99", gstin="32AAAAA0000A1Z5",  # placeholder, not a real registration
        upi_id="demo.mcskochi@upi",
        google_maps_url="https://maps.google.com/?q=Providence+Junction+Kacheripady+Kochi",
        google_review_url="https://search.google.com/local/writereview?placeid=DEMO", subscription_plan="pro",
        whatsapp_phone_number_id="demo-mcs", whatsapp_app_secret_encrypted=encrypt("demo-app-secret"),
        whatsapp_verify_token_encrypted=encrypt("demo-verify"), razorpay_webhook_secret_encrypted=encrypt("demo-rzp-secret"))
    for name, email, role in (("MCS Owner", "owner@mcskochi.in", "owner"), ("Designer", "designer@mcskochi.in", "designer"),
                              ("Counter", "counter@mcskochi.in", "counter_staff"),
                              ("Operator", "operator@mcskochi.in", "machine_operator")):
        _user(mcs, name, email, role)
    with tenant_scope(mcs.id):
        have = set(db.scalars(select(RateCardItem.name)))
        for cat, name, kind, rate, minimum, tiers, addons, gst in RATES:
            if name not in have:
                db.add(RateCardItem(category=cat, name=name, pricing_type=kind, base_rate=rate, min_chargeable_units=minimum,
                                    tier_json=tiers, addons_json=addons, gst_percent=gst, instant_price=name in INSTANT,
                                    pack_size=100 if "box of 100" in name else 1))
        db.flush()
        if not db.scalar(select(Job.id).limit(1)):
            _jobs()
        db.flush()
        if not db.scalar(select(WhatsAppSession.id).limit(1)):
            _chats()
        db.flush()
    hub, _ = _tenant(name="Kochi Print Hub", slug="kochi-print-hub", email="owner@kochiprinthub.in")
    _user(hub, "Hub Owner", "owner@kochiprinthub.in", "owner")
    db.commit()


if __name__ == "__main__":
    app = create_app(run_worker=False)
    if app.config["SC"].is_prod:
        raise SystemExit("Demo accounts must not be created in production.")
    with app.app_context():
        run()
    print("Seeded. Log in as owner@mcskochi.in / Demo@1234")
