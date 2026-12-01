"""Builds one merged lineup from every active provider.

Streams that are the same channel (same tvg-id or same cleaned-up name) across providers become ONE
channel with every provider's stream attached as failovers, ordered by each provider's stream limit.
Only channels in the groups the lineup owns are touched, so manually added groups are left alone.
"""
import functools, re, unicodedata
from collections import defaultdict

try:
    from .stations import parse_station_name
except ImportError:
    from stations import parse_station_name

JUNK = re.compile(r"\b(hd|fhd|uhd|4k|sd|hevc|h265|lb|hb|backup|alt|alternative|\(.*?\)|\[.*?\])\b", re.I)
PREFIX = re.compile(r"^\s*(us|usa|united states|uk|ca|au)\s*[:|\-]?\s+", re.I)
# "DE: RTL" on streams, "AR | beIN" on groups. Streams only count "XX:" so US state locals like
# "IL | Springfield | CBS" aren't mistaken for Israel.
CODE = re.compile(r"^\s*([A-Z]{2,4})\s*:")
GROUP_CODE = re.compile(r"^\s*([A-Z]{2,4})\s*[:|]")
# Groups named "Australia | Bar TV", "Brazil Locals", "India - भारत": the country leads the name.
NAME_CODES = {"australia": "AU", "australian": "AU", "brazilian": "BR", "italian": "IT", "puerto rico": "PR", "canada": "CA", "canadian": "CA", "india": "IN", "indian": "IN", "mexico": "MX",
              "france": "FR", "french": "FR", "germany": "DE", "deutschland": "DE", "german": "DE", "spain": "ES",
              "españa": "ES", "spanish": "ES", "italy": "IT", "italia": "IT", "portugal": "PT", "brazil": "BR",
              "brasil": "BR", "netherlands": "NL", "dutch": "NL", "ireland": "IE", "irish": "IE", "new zealand": "NZ",
              "philippines": "PH", "philippine": "PH", "filipino": "PH", "jamaica": "JM", "caribbean": "JM", "carib": "JM"}
COUNTRY_NAME = re.compile(r"^\W*(" + "|".join(sorted(NAME_CODES, key=len, reverse=True)) + r"|turkey|türkiye|turkish|arab|arabic"
                          r"|china|chinese|ex-?yu|romania|românia|africa|african|russia|russian|poland|polska|polish"
                          r"|argentina|hungary|croatia|vietnam|vietnamese|bulgaria|latin|latino|peru|chile|greece|greek"
                          r"|indonesia|indonesian|iran|persian|czech|czechia|israel|pakistan|colombia|denmark|switzerland"
                          r"|korea|korean|japan|japanese|thai|thailand|sweden|norway|finland|belgium|austria|albania"
                          r"|serbia|bosnia|slovenia|slovakia|ukraine|malaysia|bangladesh|sri lanka|nepal|afghan|kurdish"
                          r"|somali|ethiopia|nigeria|ghana|kenya|haiti|venezuela|ecuador|bolivia|uruguay|paraguay|cuba"
                          r"|egypt|morocco|algeria|tunisia|iraq|syria|lebanon|saudi|emirates|armenia|macedonia|cyprus"
                          r"|hong kong|taiwan|lebanese|pakistani|malta|dominican|república|costa rica|honduras|guatemala|el salvador|nicaragua|panam[aá]|afghanistan|singapore|azerbaijan|united arab emirates|south africa|tajikistan|punjabi|tamil|telugu|hindi|urdu|bengali|malayalam|portuguese)\b", re.I)
COUNTRY_CODES = set("""AD AE AF AL AM AO AR AT AU AZ BA BD BE BG BH BO BR BY CA CH CL CN CO CR CU CY CZ DE DK DO DZ
EC EE EG ES ET FI FR GB GE GH GR GT HK HN HR HT HU ID IE IL IN IQ IR IS IT JM JO JP KE KR KW KZ LB LK LT LU LV LY MA MK
MT MX MY NG NI NL NO NP NZ OM PA PE PH PK PL PR PS PT PY QA RO RS RU SA SE SG SI SK SN SV SY TH TN TR TW TZ UA UG UK US
UY UZ VE VN YE ZA USA GER FRA ESP ITA POR POL NED SWE NOR DEN FIN TUR ARA RUS BRA ARG MEX IND PAK EXYU AFR CAN AUS IRE CAR""".split())
EMPTY_EVENT = re.compile(r"no events?\b|no games?\b|off ?air|^[^:]*:\s*$|\(209\d", re.I)
ADD_BACK_START = 80000


ALIASES = ((re.compile(r"\s*&\s*"), " and "), (re.compile(r"\bnational geographic\b", re.I), "nat geo"),
           (re.compile(r"\s+east$", re.I), ""), (re.compile(r"\s+(tv|channel|network)\s*$", re.I), ""))
INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
# West/Pacific feeds run 3 hours behind, so they never back up the East/national feed; "(East)" is the plain feed.
WEST = re.compile(r"[(\[]\s*(west|pacific|pt)\s*[)\]]|\bpacific\s*$", re.I)
RADIO = re.compile(r"\bradio\b|sirius", re.I)
EAST = re.compile(r"[(\[]\s*(east|et)\s*[)\]]", re.I)


def clean(name):
    """Superscript tags (ᶠʰᵈ) become plain letters; invisible padding goes."""
    return INVISIBLE.sub("", unicodedata.normalize("NFKC", name or ""))


def quality(name):
    n = clean(name).lower()
    for q, rx in ((3, r"\b(4k|uhd|2160p?)\b"), (2, r"\b(fhd|1080[pi]?)\b"), (1, r"\b(hd|720p)\b"), (-1, r"\b(sd|480p|576p)\b")):
        if re.search(rx, n):
            return q
    return 0


def order_key(s, rank):
    """SD after everything; then provider order; within a provider the sharper copy first (4K counts as FHD)."""
    q = quality(s.name)
    return (q < 0, bool(FAST.search(s.name or "")), rank.get(s.m3u_account_id, 99), -min(q, 2), s.id)
# Free/FAST copies are kept as last-resort backups only.
FAST = re.compile(r"^\s*(plex|xumo|pluto|tubi|stirr|roku|samsung|vizio|lg|amazon us|local now|distro)\b", re.I)


def name_key(name):
    n = JUNK.sub(" ", PREFIX.sub("", EAST.sub(" ", WEST.sub(" west ", clean(name)))))
    for rx, rep in ALIASES:
        n = rx.sub(rep, n.strip())
    return re.sub(r"[^a-z0-9]+", "", n.lower())


def stream_keys(s, local):
    t = tvg_key(s.tvg_id)
    return [k for k in ("t:" + t if t else "", "n:" + name_key(s.name), station_merge_key(s.name) if local else "")
            if len(k) > 4]


def station_merge_key(name):
    """Network + call sign for local affiliates, so "US CBS 31 (WMBD) Peoria" and "IL | Peoria | CBS WMBD" merge."""
    p = parse_station_name(clean(name))
    if not p.get("call") or p.get("network") in (None, "", "Other"):
        return ""
    return f"s:{p['network']}:{p['station_key']}".lower()


def tvg_key(t):
    t = (t or "").strip().lower()
    return "" if not t or "dummy" in t or t in ("none", "null") else t


def natural(n):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", n.lower())]


def with_add_backs(cfg, names):
    """Each restored provider group becomes its own lineup group, exactly as the provider named it."""
    groups = list(cfg.get("groups", []))
    have = {g["name"] for g in groups}
    for i, n in enumerate(x.strip() for x in names if x.strip()):
        if n not in have:
            groups.append({"name": n, "start": ADD_BACK_START + i * 1000, "any_country": True, "merge": False,
                           "sources": ["^" + re.escape(n) + "$"]})
    return {**cfg, "groups": groups}


class Curator:
    def __init__(self, cfg, log=print):
        self.cfg, self.log = cfg, log
        self.allowed = {c.strip().upper() for c in (cfg.get("countries") or "").split("|") if c.strip()}
        self.skip = re.compile(cfg["skip_groups"], re.I) if cfg.get("skip_groups") else None
        self.own = {g["name"] for g in cfg.get("groups", [])}
        self.claimed = set()
        self.epg = {}
        self._index, self.group_names = None, {}

    def foreign(self, name, group=False):
        if not self.allowed:
            return False
        m = (GROUP_CODE if group else CODE).match(name or "")
        if m and m.group(1) in COUNTRY_CODES:
            return m.group(1) not in self.allowed
        n = group and COUNTRY_NAME.match(name or "")
        return bool(n) and NAME_CODES.get(n.group(1).lower(), "??") not in self.allowed

    def claim(self, spec, all_groups):
        pats = [re.compile(p, re.I) for p in spec["sources"]]
        skip = re.compile(spec["skip_groups"], re.I) if spec.get("skip_groups") else None
        groups = [g for g in all_groups
                  if g.id not in self.claimed and (g.name not in self.own or g.name == spec["name"])
                  and any(p.search(g.name) for p in pats)
                  and not (self.skip and self.skip.search(g.name)) and not (skip and skip.search(g.name))
                  and (spec.get("any_country") or not self.foreign(g.name, group=True))]
        self.claimed.update(g.id for g in groups)
        return groups

    def build_group(self, spec, rank, all_groups):
        from apps.channels.models import Stream
        groups = self.claim(spec, all_groups)
        streams = list(Stream.objects.filter(channel_group__in=groups, m3u_account__is_active=True, is_stale=False)
                       .select_related("m3u_account"))
        if not spec.get("any_country"):
            streams = [s for s in streams if not self.foreign(s.name)]
        if self.cfg.get("drop_empty_events") and spec.get("merge") is False:
            streams = [s for s in streams if not EMPTY_EVENT.search(s.name or "")]
        if spec.get("exclude"):
            ex = re.compile(spec["exclude"], re.I)
            streams = [s for s in streams if not ex.search(s.name or "")]
        if spec.get("include"):
            inc = re.compile(spec["include"], re.I)
            streams = [s for s in streams if inc.search(s.name or "")]
        parent = list(range(len(streams)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        seen = {}
        if spec.get("merge", True):
            local = {g.id for g in groups if "local" in g.name.lower()}
            for i, s in enumerate(streams):
                for k in stream_keys(s, s.channel_group_id in local):
                    if k in seen:
                        parent[find(i)] = find(seen[k])
                    else:
                        seen[k] = i
        clusters = defaultdict(list)
        for i, s in enumerate(streams):
            clusters[find(i)].append(s)
        out = []
        for members in clusters.values():
            if len({s.m3u_account_id for s in members}) < spec.get("min_providers", 1):
                continue
            members.sort(key=lambda s: order_key(s, rank))
            if spec.get("merge", True) and spec.get("backups", True):
                members += self.backups(members, rank, all_groups)
            names = sorted({PREFIX.sub("", s.name).strip() for s in members}, key=lambda n: (len(n), n))
            tvg = next((s.tvg_id for s in members if tvg_key(s.tvg_id)), "")
            out.append({"name": names[0], "tvg_id": tvg, "logo": next((s.logo_url for s in members if s.logo_url), ""),
                        "streams": members})
        out.sort(key=lambda c: natural(c["name"]))
        return [g.name for g in groups], out

    def backups(self, members, rank, all_groups):
        """Same channel from providers missing in this cluster, found in any of their non-foreign groups."""
        idx = self.backup_index(all_groups)
        have = {s.m3u_account_id for s in members}
        local = any("local" in self.group_names.get(s.channel_group_id, "") for s in members)
        found = {}
        for s in members:
            for k in stream_keys(s, local):
                for acct, cands in idx.get(k, {}).items():
                    if acct not in have and acct not in found and len(cands) <= 6:
                        found[acct] = min(cands, key=lambda c: order_key(c, rank))
        return sorted(found.values(), key=lambda c: order_key(c, rank))

    def backup_index(self, all_groups):
        if self._index is not None:
            return self._index
        from apps.channels.models import Stream
        self.group_names = {g.id: g.name.lower() for g in all_groups}
        # Radio is audio only, so it never backs up a TV channel.
        ok = {g.id for g in all_groups if not self.foreign(g.name, group=True)
              and not (self.skip and self.skip.search(g.name)) and not RADIO.search(g.name)}
        self._index = defaultdict(lambda: defaultdict(list))
        for s in (Stream.objects.filter(m3u_account__is_active=True, is_stale=False, channel_group_id__in=ok)
                  .only("id", "name", "tvg_id", "m3u_account_id", "channel_group_id").iterator(chunk_size=5000)):
            if self.foreign(s.name):
                continue
            for k in stream_keys(s, "local" in self.group_names.get(s.channel_group_id, "")):
                self._index[k][s.m3u_account_id].append(s)
        return self._index

    def epg_for(self, tvg):
        from apps.epg.models import EPGData
        if not tvg_key(tvg):
            return None
        if not self.epg:
            for e in EPGData.objects.exclude(tvg_id=None).order_by("-id"):
                self.epg[e.tvg_id.lower()] = e
        return self.epg.get(tvg.lower())

    @functools.lru_cache(maxsize=None)
    def logo_for(self, url):
        from apps.channels.models import Logo
        if not url:
            return None
        try:
            return Logo.objects.get_or_create(url=url, defaults={"name": url.rsplit("/", 1)[-1][:200]})[0]
        except Exception:
            return None

    def hidden(self):
        """Provider groups the lineup leaves out, with stream counts and the reason."""
        from django.db.models import Count
        from apps.channels.models import ChannelGroup, Stream
        all_groups = list(ChannelGroup.objects.all())
        for spec in self.cfg.get("groups", []):
            self.claim(spec, all_groups)
        counts = {r["channel_group"]: r["n"] for r in Stream.objects.filter(m3u_account__is_active=True, is_stale=False)
                  .values("channel_group").annotate(n=Count("id"))}
        rows = []
        for g in all_groups:
            if g.id in self.claimed or g.name in self.own or not counts.get(g.id):
                continue
            why = ("skipped" if self.skip and self.skip.search(g.name)
                   else "other country" if self.foreign(g.name, group=True) else "no matching group")
            rows.append({"group": g.name, "streams": counts[g.id], "why": why})
        return sorted(rows, key=lambda r: natural(r["group"]))

    def run(self, apply=False, progress=lambda p, m: None):
        from django.db import transaction
        from apps.channels.models import Channel, ChannelGroup, ChannelStream
        from apps.m3u.models import M3UAccount
        accts = sorted(M3UAccount.objects.filter(is_active=True),
                       key=lambda a: (-(a.max_streams or 0), -(getattr(a, "priority", 0) or 0), a.id))
        rank = {a.id: i for i, a in enumerate(accts)}
        self.log.info("provider order: " + ", ".join(f"{a.name}({a.max_streams})" for a in accts))
        all_groups = list(ChannelGroup.objects.all())
        specs = self.cfg.get("groups", [])
        summary = []
        for n, spec in enumerate(specs):
            progress(int(100 * n / max(1, len(specs))), spec["name"])
            src, chans = self.build_group(spec, rank, all_groups)
            row = {"group": spec["name"], "channels": len(chans), "source_groups": len(src),
                   "with_guide": sum(1 for c in chans if self.epg_for(c["tvg_id"])), "removed": 0}
            summary.append(row)
            if not apply:
                continue
            with transaction.atomic():
                group, _ = ChannelGroup.objects.get_or_create(name=spec["name"])
                # Keep each channel's id (players hold it) even when its primary stream changes.
                existing = {}
                for cs in (ChannelStream.objects.filter(channel__channel_group=group)
                           .select_related("channel").order_by("-order")):
                    existing[cs.stream_id] = cs.channel
                used = set()
                num = float(spec.get("start", 1000))
                rows, new, old = [], [], []
                for c in chans:
                    ch = next((existing[st.id] for st in c["streams"]
                               if st.id in existing and existing[st.id].id not in used), None) or Channel(channel_group=group)
                    if ch.pk:
                        used.add(ch.id)
                    ch.name, ch.tvg_id, ch.channel_number = c["name"], c["tvg_id"] or None, num
                    ch.epg_data = self.epg_for(c["tvg_id"]) or ch.epg_data
                    ch.logo = self.logo_for(c["logo"]) or ch.logo
                    (old if ch.pk else new).append(ch)
                    rows.append((ch, c))
                    num += 1
                Channel.objects.bulk_create(new, batch_size=1000)
                Channel.objects.bulk_update(old, ["name", "tvg_id", "channel_number", "epg_data", "logo"], batch_size=1000)
                ChannelStream.objects.filter(channel__channel_group=group).delete()
                ChannelStream.objects.bulk_create(
                    [ChannelStream(channel=ch, stream=st, order=i) for ch, c in rows for i, st in enumerate(c["streams"])],
                    batch_size=5000)
                gone = Channel.objects.filter(channel_group=group).exclude(id__in={ch.id for ch, _ in rows})
                row["removed"] = gone.count()
                gone.delete()
        progress(100, "done")
        return summary
