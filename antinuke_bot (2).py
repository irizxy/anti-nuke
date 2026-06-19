"""
Discord Anti-Nuke Bot
Requirements: pip install discord.py

Just edit the config section below — no .env needed.
"""

import discord
from discord.ext import commands
import asyncio
import datetime
from collections import defaultdict

# ── Config — EDIT THIS SECTION ───────────────────────────────────────────────

BOT_TOKEN = "MTUxNjgyMTQyODY2ODczMTYxMg.GqmYT0.UClrcrROLlV7tobQqfkevI55X1--EsdPLilFyE"

GUILD_ID = 1517328651618881536  # Replace with your server (guild) ID

# All three owner IDs — replace with your actual Discord user IDs
OWNER_IDS = {
    1478791537696706580,   # Owner 1 — replace with real ID
    1517208749779980350,   # Owner 2 — replace with real ID
    1067832051669143612,   # Owner 3 — replace with real ID
}

LOG_CHANNEL_ID = 1517594169625940169  # Replace with your log channel ID

# Thresholds: (max_actions, within_seconds)
THRESHOLDS = {
    "channel_delete": (2, 10),
    "channel_create": (4, 10),
    "role_delete":    (2, 10),
    "role_create":    (5, 10),
    "ban":            (3, 10),
    "kick":           (3, 10),
    "webhook_create": (3, 10),
    "webhook_delete": (3, 10),
}

# ── Whitelist (auto-includes all owners) ─────────────────────────────────────
WHITELIST: set = set(OWNER_IDS)

# ── State tracking ────────────────────────────────────────────────────────────
action_log: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
snapshots:  dict = {}
punished:   set  = set()

# ── Bot setup ─────────────────────────────────────────────────────────────────
intents = discord.Intents.all()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)


# ── Owner check (supports multiple owners) ────────────────────────────────────
def is_owner():
    async def predicate(ctx: commands.Context):
        return ctx.author.id in OWNER_IDS
    return commands.check(predicate)


# ── Helpers ───────────────────────────────────────────────────────────────────

def take_snapshot(guild: discord.Guild):
    """Save a lightweight snapshot of current channels and roles."""
    snapshots[guild.id] = {
        "channels": [
            {
                "name":     ch.name,
                "type":     ch.type,
                "category": ch.category_id,
                "position": ch.position,
            }
            for ch in guild.channels
        ],
        "roles": [
            {
                "name":        r.name,
                "permissions": r.permissions.value,
                "color":       r.color.value,
                "hoist":       r.hoist,
                "mentionable": r.mentionable,
                "position":    r.position,
            }
            for r in guild.roles
            if not r.is_default()
        ],
    }


def track_action(guild_id: int, user_id: int, action: str) -> bool:
    """Record an action timestamp and return True if threshold is exceeded."""
    if action not in THRESHOLDS:
        return False

    max_count, window = THRESHOLDS[action]
    now = datetime.datetime.utcnow().timestamp()

    action_log[guild_id][user_id][action] = [
        t for t in action_log[guild_id][user_id][action] if now - t < window
    ]
    action_log[guild_id][user_id][action].append(now)

    return len(action_log[guild_id][user_id][action]) >= max_count


async def punish(guild: discord.Guild, user_id: int, reason: str):
    """Strip roles, ban the offender, alert all owners, and log the incident."""
    if user_id in punished or user_id in WHITELIST:
        return
    punished.add(user_id)

    member = guild.get_member(user_id)

    # 1. Strip all roles
    if member:
        try:
            safe_roles = [r for r in member.roles if r.is_default()]
            await member.edit(roles=safe_roles, reason=f"Anti-Nuke: {reason}")
        except discord.Forbidden:
            pass

    # 2. Ban
    try:
        await guild.ban(
            discord.Object(id=user_id),
            reason=f"Anti-Nuke: {reason}",
            delete_message_days=0,
        )
    except discord.Forbidden:
        pass

    # 3. Build embed
    embed = discord.Embed(
        title="🚨 Anti-Nuke Triggered",
        color=discord.Color.red(),
        timestamp=datetime.datetime.utcnow(),
    )
    embed.add_field(name="Server",  value=guild.name,              inline=True)
    embed.add_field(name="User ID", value=str(user_id),            inline=True)
    embed.add_field(name="Reason",  value=reason,                  inline=False)
    embed.add_field(name="Action",  value="Roles stripped + Banned", inline=False)

    # 4. DM ALL owners
    for owner_id in OWNER_IDS:
        owner = bot.get_user(owner_id)
        if owner:
            try:
                await owner.send(embed=embed)
            except discord.Forbidden:
                pass

    # 5. Post to log channel
    if LOG_CHANNEL_ID:
        log_ch = guild.get_channel(LOG_CHANNEL_ID)
        if log_ch:
            try:
                await log_ch.send(embed=embed)
            except discord.Forbidden:
                pass

    # Allow re-triggering after 30s
    await asyncio.sleep(30)
    punished.discard(user_id)


async def get_audit_user(guild: discord.Guild, action: discord.AuditLogAction):
    """Return the user ID of the most recent audit log entry for an action."""
    try:
        async for entry in guild.audit_logs(limit=1, action=action):
            return entry.user_id
    except discord.Forbidden:
        pass
    return None


# ── Events ────────────────────────────────────────────────────────────────────

@bot.event
async def on_ready():
    print(f"[Anti-Nuke] Online as {bot.user} (ID: {bot.user.id})")
    print(f"[Anti-Nuke] Owners: {OWNER_IDS}")
    for guild in bot.guilds:
        take_snapshot(guild)
        print(f"[Anti-Nuke] Snapshot taken for: {guild.name}")


@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    guild = channel.guild
    user_id = await get_audit_user(guild, discord.AuditLogAction.channel_delete)
    if user_id and user_id not in WHITELIST:
        if track_action(guild.id, user_id, "channel_delete"):
            await punish(guild, user_id, f"Mass channel deletion (deleted #{channel.name})")


@bot.event
async def on_guild_channel_create(channel: discord.abc.GuildChannel):
    guild = channel.guild
    user_id = await get_audit_user(guild, discord.AuditLogAction.channel_create)
    if user_id and user_id not in WHITELIST:
        if track_action(guild.id, user_id, "channel_create"):
            await punish(guild, user_id, f"Mass channel creation (created #{channel.name})")


@bot.event
async def on_guild_role_delete(role: discord.Role):
    guild = role.guild
    user_id = await get_audit_user(guild, discord.AuditLogAction.role_delete)
    if user_id and user_id not in WHITELIST:
        if track_action(guild.id, user_id, "role_delete"):
            await punish(guild, user_id, f"Mass role deletion (deleted @{role.name})")


@bot.event
async def on_guild_role_create(role: discord.Role):
    guild = role.guild
    user_id = await get_audit_user(guild, discord.AuditLogAction.role_create)
    if user_id and user_id not in WHITELIST:
        if track_action(guild.id, user_id, "role_create"):
            await punish(guild, user_id, f"Mass role creation (created @{role.name})")


@bot.event
async def on_member_ban(guild: discord.Guild, user: discord.User):
    actor_id = await get_audit_user(guild, discord.AuditLogAction.ban)
    if actor_id and actor_id not in WHITELIST and actor_id != bot.user.id:
        if track_action(guild.id, actor_id, "ban"):
            await punish(guild, actor_id, f"Mass banning (banned {user})")


@bot.event
async def on_member_remove(member: discord.Member):
    guild = member.guild
    actor_id = await get_audit_user(guild, discord.AuditLogAction.kick)
    if actor_id and actor_id not in WHITELIST and actor_id != bot.user.id:
        if track_action(guild.id, actor_id, "kick"):
            await punish(guild, actor_id, f"Mass kicking (kicked {member})")


@bot.event
async def on_webhooks_update(channel: discord.abc.GuildChannel):
    guild = channel.guild
    for audit_action, action_key in [
        (discord.AuditLogAction.webhook_create, "webhook_create"),
        (discord.AuditLogAction.webhook_delete, "webhook_delete"),
    ]:
        actor_id = await get_audit_user(guild, audit_action)
        if actor_id and actor_id not in WHITELIST:
            if track_action(guild.id, actor_id, action_key):
                await punish(guild, actor_id, f"Suspicious webhook activity in #{channel.name}")


# ── Commands (usable by all 3 owners) ────────────────────────────────────────

@bot.command(name="snapshot")
@is_owner()
async def cmd_snapshot(ctx: commands.Context):
    """Manually refresh the server snapshot."""
    take_snapshot(ctx.guild)
    await ctx.send("✅ Snapshot refreshed.")


@bot.command(name="whitelist_add")
@is_owner()
async def cmd_whitelist_add(ctx: commands.Context, user: discord.User):
    """Add a user to the anti-nuke whitelist."""
    WHITELIST.add(user.id)
    await ctx.send(f"✅ {user} added to whitelist.")


@bot.command(name="whitelist_remove")
@is_owner()
async def cmd_whitelist_remove(ctx: commands.Context, user: discord.User):
    """Remove a user from the whitelist (cannot remove owners)."""
    if user.id in OWNER_IDS:
        await ctx.send("❌ Cannot remove an owner from the whitelist.")
        return
    WHITELIST.discard(user.id)
    await ctx.send(f"✅ {user} removed from whitelist.")


@bot.command(name="whitelist_list")
@is_owner()
async def cmd_whitelist_list(ctx: commands.Context):
    """Show all whitelisted user IDs."""
    ids = ", ".join(str(i) for i in WHITELIST) or "None"
    await ctx.send(f"🛡️ Whitelisted IDs: {ids}")


@bot.command(name="antinuke_status")
@is_owner()
async def cmd_status(ctx: commands.Context):
    """Show current anti-nuke thresholds and owners."""
    lines = [f"`{k}`: {v[0]} actions / {v[1]}s" for k, v in THRESHOLDS.items()]
    owner_line = "👑 Owners: " + ", ".join(f"<@{i}>" for i in OWNER_IDS)
    await ctx.send(f"**Anti-Nuke Status**\n{owner_line}\n\n" + "\n".join(lines))


# ── Periodic snapshot refresh ─────────────────────────────────────────────────

async def auto_snapshot():
    await bot.wait_until_ready()
    while not bot.is_closed():
        for guild in bot.guilds:
            take_snapshot(guild)
        await asyncio.sleep(3600)


# ── Entry point ───────────────────────────────────────────────────────────────

async def main():
    async with bot:
        bot.loop.create_task(auto_snapshot())
        await bot.start(BOT_TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
