import datetime, json, os
from . import lineup, locals as local_channels, members, stations, tasks

S_LINEUP, S_HIDDEN, S_MEMBERS, S_SCHEDULE = "sec_lineup", "sec_hidden", "sec_members", "sec_schedule"


class Plugin:
    name = "Lineup Manager"
    version = "0.3.0"
    description = ("One clean guide from all your providers (same channels merged with failover), a report of "
                   "everything left out with one-line add-back, and friends & family logins with expiry dates.")
    author = "dispatcharr-lineup-manager contributors"
    help_url = "https://github.com/neilyboy/dispatcharr-lineup-manager"

    fields = [
        {"id": S_LINEUP, "label": "Lineup", "type": "section"},
        {"id": "countries", "label": "Countries to keep", "type": "string", "default": "US|USA|UK|GB", "section": S_LINEUP,
         "help_text": "Provider groups and channels prefixed with any other country code (DE:, AR |, ...) are left out. "
                      "Blank keeps every country."},
        {"id": "lineup_config", "label": "Lineup groups (JSON, optional)", "type": "text", "rows": 8, "default": "",
         "section": S_LINEUP,
         "help_text": "Blank uses the bundled US + UK + sports lineup. Paste your own {\"groups\": [...]} to change it; "
                      "see the README for the format."},
        {"id": "zip", "label": "ZIP code for local channels", "type": "string", "default": "", "section": S_LINEUP,
         "placeholder": "e.g. 90210",
         "help_text": "Fills the Locals group with the ABC, CBS, NBC, FOX, PBS and CW stations nearest you, found from your "
                      "providers' own channel names. Blank keeps the Locals group as configured."},
        {"id": "national_locals", "label": "National locals", "type": "boolean", "default": True, "section": S_LINEUP,
         "help_text": "Adds every English-language ABC, CBS, NBC, FOX, PBS, CW, MyNetwork and independent station your "
                      "providers carry, one 'Locals — <state>' group per state (channels from 100000). Handy when a game "
                      "is on a network your own locals don't show."},
        {"id": "sync_limits", "label": "Read stream limits from Xtream providers", "type": "boolean", "default": False,
         "section": S_LINEUP, "help_text": "Asks each Xtream provider for its connection limit and updates the account."},

        {"id": S_HIDDEN, "label": "Left out / add back", "type": "section", "collapsed": True},
        {"id": "add_back", "label": "Add these provider groups back", "type": "text", "rows": 4, "default": "",
         "section": S_HIDDEN,
         "help_text": "One provider group name per line, copied from the 'What's left out' report. Each becomes its "
                      "own guide group, numbered from 80000."},

        {"id": S_MEMBERS, "label": "Members", "type": "section"},
        {"id": "members", "label": "Members", "type": "table", "default": [], "section": S_MEMBERS,
         "columns": [
             {"id": "name", "label": "Name", "type": "string"},
             {"id": "username", "label": "Username", "type": "string"},
             {"id": "stream_limit", "label": "Streams", "type": "number"},
             {"id": "expires", "label": "Expires (YYYY-MM-DD)", "type": "string"},
             {"id": "enabled", "label": "On", "type": "boolean"},
             {"id": "notes", "label": "Notes", "type": "string"},
         ]},
        {"id": "member_profile", "label": "Channel profile for members", "type": "string", "default": "",
         "section": S_MEMBERS, "help_text": "Optional. Blank gives members every channel."},
        {"id": "public_url", "label": "Server address members use", "type": "string", "default": "",
         "placeholder": "https://tv.example.com", "section": S_MEMBERS,
         "help_text": "Shown on setup cards. Use your HTTPS domain for members outside your home."},
        {"id": "renew_who", "label": "Renew", "type": "string", "default": "", "section": S_MEMBERS,
         "placeholder": "alice, bob   (or: all)"},
        {"id": "renew_months", "label": "Renew by (months)", "type": "number", "default": 3, "section": S_MEMBERS},

        {"id": S_SCHEDULE, "label": "Schedule", "type": "section", "collapsed": True},
        {"id": "every_hours", "label": "Rebuild the lineup and check members every (hours)", "type": "number",
         "default": 2, "section": S_SCHEDULE},
    ]

    actions = [
        {"id": "preview", "label": "Preview lineup", "async": True,
         "description": "Shows what each guide group would get. Changes nothing."},
        {"id": "apply", "label": "Build lineup", "async": True, "button_color": "blue",
         "description": "Builds the guide groups from every active provider.",
         "confirm": {"required": True, "title": "Build the lineup?",
                     "message": "Channels in the lineup's own groups are replaced. Other groups are not touched."}},
        {"id": "locals", "label": "Find local channels", "async": True,
         "description": "Shows which local stations the ZIP code picks. Changes nothing."},
        {"id": "hidden", "label": "What's left out", "async": True,
         "description": "Lists provider groups not in the guide. Copy names into 'Add back'."},
        {"id": "sync_members", "label": "Save members", "button_color": "green",
         "description": "Creates new members' logins and turns off expired or removed members."},
        {"id": "renew", "label": "Renew", "description": "Extends the members named in 'Renew'."},
        {"id": "cards", "label": "Setup cards", "description": "Login details to send each member."},
        {"id": "backup", "label": "Export settings",
         "description": "Saves lineup + members (no passwords) to the plugin's data folder."},
        {"id": "refresh", "label": "Run scheduled job now", "async": True,
         "description": "What the schedule runs: provider limits, lineup build, member check."},
        {"id": "schedule", "label": "Turn on schedule",
         "description": "Rebuilds the lineup and checks expiries on the interval set under Schedule."},
    ]

    # ---- helpers -------------------------------------------------------------------------------
    @staticmethod
    def lineup_cfg(settings, data_dir=None, log=None):
        raw = (settings.get("lineup_config") or "").strip()
        if raw:
            cfg = json.loads(raw)
        else:
            with open(os.path.join(os.path.dirname(__file__), "lineup.example.json"), encoding="utf-8") as f:
                cfg = json.load(f)
        if "countries" in settings:
            cfg["countries"] = settings.get("countries") or ""
        if (settings.get("zip") or "").strip():
            for g in cfg.get("groups", []):
                if g.get("name") == "Locals":
                    try:
                        g["include"] = local_channels.find(settings["zip"], g.get("sources", []), data_dir)["include"]
                    except Exception as e:  # keep the configured Locals group rather than fail the whole build
                        if log:
                            log.warning("Local channels by ZIP: %s", e)
        return lineup.with_add_backs(cfg, (settings.get("add_back") or "").splitlines())

    def after_provider_refresh(self, settings, log, progress, data_dir):
        """Providers refresh one after another, so wait for the last one and build once."""
        import time
        d = data_dir or "/tmp"
        os.makedirs(d, exist_ok=True)
        mark, token = os.path.join(d, ".provider-refresh"), str(time.time())
        with open(mark, "w") as f:
            f.write(token)
        time.sleep(90)
        with open(mark) as f:
            if f.read() != token:
                return {"status": "ok", "message": "Another provider refreshed since; that run rebuilds."}
        return self.refresh(settings, log, progress, data_dir)

    def refresh(self, settings, log, progress=lambda p, m: None, data_dir=None):
        import fcntl
        d = data_dir or "/tmp"
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, ".rebuild.lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # one rebuild at a time (schedule, provider refresh, button)
            return self._refresh(settings, log, progress, data_dir)

    def _refresh(self, settings, log, progress=lambda p, m: None, data_dir=None):
        if settings.get("sync_limits"):
            sync_limits(log)
        summary = lineup.Curator(self.lineup_cfg(settings, data_dir, log), log).run(apply=True, progress=progress)
        nat = self.national(settings, True, log)
        result = members.sync(settings.get("members") or [], settings.get("member_profile") or "")
        total = sum(r["channels"] for r in summary)
        return {"status": "ok", "message": f"Lineup rebuilt: {total} channels in {len(summary)} groups{nat['text']}. "
                                           f"{len(result)} members checked.", "groups": summary, "members": result,
                "national_locals": nat.get("groups", [])}

    @staticmethod
    def national(settings, apply, log):
        if not settings.get("national_locals", True):
            return {"text": ""}
        try:
            r = stations.national(apply=apply, log=log)
        except Exception as e:  # the main lineup is already built; report and carry on
            log.warning("National locals: %s", e)
            return {"text": f", national locals failed ({e})"}
        return {"text": f", plus {r['channels']} national local stations in {len(r['groups'])} state groups", **r}

    # ---- actions -------------------------------------------------------------------------------
    def run(self, action, params, context):
        settings, log = context.get("settings", {}), context["logger"]
        progress = context.get("report_progress") or (lambda p, m: None)
        if action == "locals":
            zip_code = (settings.get("zip") or "").strip()
            if not zip_code:
                return {"status": "error", "message": "Type your ZIP code under Lineup and save first."}
            base = lineup.with_add_backs(json.loads(settings["lineup_config"]) if (settings.get("lineup_config") or "").strip()
                                         else json.load(open(os.path.join(os.path.dirname(__file__), "lineup.example.json"))), [])
            spec = next((g for g in base.get("groups", []) if g.get("name") == "Locals"), None)
            if not spec:
                return {"status": "error", "message": "The lineup has no group named Locals."}
            try:
                r = local_channels.find(zip_code, spec.get("sources", []), context.get("data_dir"))
            except Exception as e:
                return {"status": "error", "message": str(e)}
            calls = r["include"].split("(")[-1].split(")")[0].replace("|", ", ")
            return {"status": "ok", "message": f"Local stations for {r['place']}: {calls} "
                    f"({len(r['stations'])} provider channels). Run Build to apply.", **r}
        try:
            cfg = self.lineup_cfg(settings, context.get("data_dir"), log)
        except (ValueError, OSError) as e:
            return {"status": "error", "message": f"Lineup groups JSON is invalid: {e}"}

        if action in ("preview", "apply"):
            if action == "apply" and settings.get("sync_limits"):
                sync_limits(log)
            summary = lineup.Curator(cfg, log).run(apply=action == "apply", progress=progress)
            nat = self.national(settings, action == "apply", log)
            total = sum(r["channels"] for r in summary)
            verb = "Built" if action == "apply" else "Would build"
            return {"status": "ok", "message": f"{verb} {total} channels in {len(summary)} groups{nat['text']}.", "groups": summary,
                    "national_locals": nat.get("groups", []), "_dispatcharr": {"refresh": "ui"}}

        if action == "on_m3u_refresh":
            if not settings.get("rebuild_on_refresh", True):
                return {"status": "ok", "message": "Rebuild after provider refresh is off."}
            return self.after_provider_refresh(settings, log, progress, context.get("data_dir"))

        if action == "refresh":
            return {**self.refresh(settings, log, progress, context.get("data_dir")), "_dispatcharr": {"refresh": "ui"}}

        if action == "hidden":
            rows = lineup.Curator(cfg, log).hidden()
            path = os.path.join(context["data_dir"], "left-out.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(f"{r['streams']:>7}  {r['group']}  ({r['why']})\n" for r in rows)
            top = ", ".join(r["group"] for r in sorted(rows, key=lambda r: -r["streams"])[:8])
            return {"status": "ok", "message": f"{len(rows)} provider groups ({sum(r['streams'] for r in rows)} streams) "
                                               f"are left out. Biggest: {top}. Full list: {path}", "left_out": rows}

        rows = settings.get("members") or []
        if action == "sync_members":
            result = members.sync(rows, settings.get("member_profile") or "")
            return {"status": "ok", "message": "; ".join(f"{r['username']}: {r['result']}" for r in result) or
                    "No members yet. Add rows to the Members table and save settings first.", "members": result}

        if action == "renew":
            rows, done = members.renew(rows, settings.get("renew_who"), int(settings.get("renew_months") or 3))
            if not done:
                return {"status": "error", "message": "Type usernames (or 'all') into Renew first."}
            save_settings({**settings, "members": rows, "renew_who": ""})
            members.sync(rows, settings.get("member_profile") or "")
            return {"status": "ok", "message": "Renewed: " + ", ".join(done), "_dispatcharr": {"refresh": "ui"}}

        if action == "cards":
            out = members.cards(rows, settings.get("public_url"))
            if not out:
                return {"status": "error", "message": "No members with logins yet. Run 'Save members' first."}
            return {"status": "ok", "message": " | ".join(
                f"{c['name']}: server {c['xtream_server'] or '(set Server address)'}, user {c['username']}, "
                f"password {c['password']}, expires {c['expires']}" for c in out), "cards": out}

        if action == "backup":
            stamp = datetime.date.today().isoformat()
            path = os.path.join(context["data_dir"], f"lineup-manager-{stamp}.json")
            data = {"plugin": self.name, "version": self.version, "exported": stamp,
                    "settings": {k: v for k, v in settings.items() if not k.startswith("sec_")}}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            return {"status": "ok", "message": f"Saved {path}. Passwords stay in Dispatcharr's own backups.",
                    "backup": data}

        if action == "schedule":
            hours = tasks.install_schedule(settings.get("every_hours"))
            return {"status": "ok", "message": f"Lineup rebuild and member check will run every {hours} h."}

        return {"status": "error", "message": f"Unknown action {action}"}


def save_settings(settings):
    row = tasks.config_row()
    if row:
        row.settings = settings
        row.save(update_fields=["settings"])


def sync_limits(log):
    import requests
    from apps.m3u.models import M3UAccount
    for a in M3UAccount.objects.filter(account_type="XC", is_active=True):
        try:
            info = requests.get(a.server_url.rstrip("/") + "/player_api.php",
                                params={"username": a.username, "password": a.password}, timeout=20).json()
            n = int((info.get("user_info") or {}).get("max_connections") or 0)
            if n and n != a.max_streams:
                log.info(f"stream limit {a.name}: {a.max_streams} -> {n}")
                a.max_streams = n
                a.save(update_fields=["max_streams"])
        except Exception as e:
            log.warning(f"stream limit {a.name}: could not read ({type(e).__name__})")
