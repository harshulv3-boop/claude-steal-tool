import asyncio, os, uuid
from datetime import datetime, timezone
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).parent / ".env")

HTML = """
<div style="width:900px;font-family:Arial,sans-serif;background:#0b1020;color:#ffffff;">
  <header style="display:flex;align-items:center;justify-content:space-between;padding:24px 40px;">
    <div style="font-size:20px;font-weight:700;letter-spacing:-0.5px;">Northwind</div>
    <nav style="display:flex;gap:28px;font-size:14px;color:#aab2c5;">
      <span>Product</span><span>Pricing</span><span>Docs</span><span>Company</span>
    </nav>
    <button style="background:#6366f1;color:#fff;border:none;border-radius:8px;padding:10px 18px;font-size:14px;font-weight:600;">Get started</button>
  </header>
  <section style="padding:72px 40px;display:flex;flex-direction:column;align-items:center;text-align:center;">
    <div style="background:rgba(99,102,241,0.15);color:#a5b4fc;font-size:12px;font-weight:600;padding:6px 12px;border-radius:999px;margin-bottom:24px;">NEW · v2.0 is here</div>
    <h1 style="font-size:52px;font-weight:800;line-height:60px;letter-spacing:-1.5px;margin:0;max-width:640px;">Build products your customers love</h1>
    <p style="font-size:18px;color:#aab2c5;margin-top:20px;max-width:520px;line-height:28px;">The all-in-one platform to design, ship and scale modern software. Fast, reliable and beautifully simple.</p>
    <div style="display:flex;gap:14px;margin-top:36px;">
      <button style="background:#6366f1;color:#fff;border:none;border-radius:10px;padding:14px 28px;font-size:15px;font-weight:600;">Start free trial</button>
      <button style="background:transparent;color:#fff;border:1px solid rgba(255,255,255,0.2);border-radius:10px;padding:14px 28px;font-size:15px;font-weight:600;">Book a demo</button>
    </div>
  </section>
  <section style="display:flex;gap:20px;padding:0 40px 72px;">
    <div style="flex:1;background:#141a30;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:28px;">
      <div style="width:40px;height:40px;background:#6366f1;border-radius:10px;margin-bottom:18px;"></div>
      <h3 style="font-size:18px;font-weight:700;margin:0 0 8px;">Lightning fast</h3>
      <p style="font-size:14px;color:#aab2c5;margin:0;line-height:22px;">Optimized infrastructure that scales with your team automatically.</p>
    </div>
    <div style="flex:1;background:#141a30;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:28px;">
      <div style="width:40px;height:40px;background:#22c55e;border-radius:10px;margin-bottom:18px;"></div>
      <h3 style="font-size:18px;font-weight:700;margin:0 0 8px;">Secure by default</h3>
      <p style="font-size:14px;color:#aab2c5;margin:0;line-height:22px;">Enterprise-grade security and compliance baked into every layer.</p>
    </div>
    <div style="flex:1;background:#141a30;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:28px;">
      <div style="width:40px;height:40px;background:#f59e0b;border-radius:10px;margin-bottom:18px;"></div>
      <h3 style="font-size:18px;font-weight:700;margin:0 0 8px;">Loved by teams</h3>
      <p style="font-size:14px;color:#aab2c5;margin:0;line-height:22px;">Thousands of teams trust Northwind to power their daily work.</p>
    </div>
  </section>
</div>
"""

async def main():
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    doc = {
        "id": str(uuid.uuid4()),
        "name": "Sample Landing Page",
        "image": "https://images.unsplash.com/photo-1642132652860-471b4228023e?crop=entropy&cs=srgb&fm=jpg&q=85&w=800",
        "html": HTML.strip(),
        "canvas_state": {},
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.projects.delete_many({"name": "Sample Landing Page"})
    await db.projects.insert_one(doc)
    print("Seeded project id:", doc["id"])

asyncio.run(main())
