import argparse
import base64
import ipaddress
import json
import math
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import requests
import yaml


class _NoAliasSafeDumper(yaml.SafeDumper):
    def ignore_aliases(self, data: Any) -> bool:
        return True


def dump_yaml_no_alias(data: Any, stream: Any = None) -> Any:
    return yaml.dump(data, stream=stream, Dumper=_NoAliasSafeDumper, allow_unicode=True, sort_keys=False)

GITHUB_API = "https://api.github.com"

DEFAULT_PROBE_URLS: List[str] = [
    "https://www.gstatic.com/generate_204",
    "https://www.cloudflare.com/cdn-cgi/trace",
    "https://www.googlevideo.com/generate_204",
    "https://captive.apple.com/hotspot-detect.html",
    "https://checkip.amazonaws.com/",
    "https://github.com/robots.txt",
]

DEFAULT_REQUIRED_PROBE_URL = "https://www.gstatic.com/generate_204"
DEFAULT_MIN_PROBE_OK = 4
DEFAULT_SCORE_THRESHOLD = 60.0
DEFAULT_ALL_MIN_NODES = 200
DEFAULT_HISTORY_MAX_FAILS = 2

FALLBACK_HEALTH_URL = "https://www.gstatic.com/generate_204"
FALLBACK_INTERVAL_SEC = 30
FALLBACK_TIMEOUT_MS = 2000

DEFAULT_SPEED_URL = "https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb"

DEFAULT_SPEED_FALLBACK_URLS: List[str] = [
    "https://proof.ovh.net/files/10Mb.dat",
    "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.6.tar.xz",
]

SPEED_TEST_MAX_BYTES = 2 * 1024 * 1024
SPEED_TEST_MIN_BYTES = 32 * 1024

DEFAULT_GEOIP_URLS: List[str] = [
    "https://www.cloudflare.com/cdn-cgi/trace",
    "https://api.country.is/",
    "https://get.geojs.io/v1/ip/country.json",
    "https://ipinfo.io/country",
    "https://api.ip.sb/geoip",
    "https://ifconfig.co/country-iso",
    "https://ipwho.is/",
    "https://ipleak.net/json/",
    "https://api.ipquery.io/?format=json",
]

DEFAULT_GEOIP_MIN_AGREE = 0


def _resolve_mihomo_path(mihomo_arg: str) -> str:
    raw = (mihomo_arg or "").strip() or "mihomo"
    if os.path.isfile(raw):
        return os.path.abspath(raw)
    found_in_path = shutil.which(raw)
    if found_in_path:
        return found_in_path
    if os.path.basename(raw).lower() in ("mihomo", "mihomo.exe"):
        search_dirs = [os.path.dirname(os.path.abspath(__file__)), os.getcwd()]
        for d in search_dirs:
            for cand_name in ("mihomo.exe", "mihomo"):
                cand = os.path.join(d, cand_name)
                if os.path.isfile(cand):
                    return cand
    return raw

COUNTRY_CN_NAMES: Dict[str, str] = {
    "AD": "安道尔", "AE": "阿联酋", "AF": "阿富汗", "AG": "安提瓜和巴布达", "AI": "安圭拉",
    "AL": "阿尔巴尼亚", "AM": "亚美尼亚", "AO": "安哥拉", "AQ": "南极洲", "AR": "阿根廷",
    "AS": "美属萨摩亚", "AT": "奥地利", "AU": "澳大利亚", "AW": "阿鲁巴", "AX": "奥兰群岛",
    "AZ": "阿塞拜疆", "BA": "波黑", "BB": "巴巴多斯", "BD": "孟加拉国", "BE": "比利时",
    "BF": "布基纳法索", "BG": "保加利亚", "BH": "巴林", "BI": "布隆迪", "BJ": "贝宁",
    "BL": "圣巴泰勒米", "BM": "百慕大", "BN": "文莱", "BO": "玻利维亚", "BQ": "荷兰加勒比区",
    "BR": "巴西", "BS": "巴哈马", "BT": "不丹", "BV": "布韦岛", "BW": "博茨瓦纳",
    "BY": "白俄罗斯", "BZ": "伯利兹", "CA": "加拿大", "CC": "科科斯群岛", "CD": "刚果(金)",
    "CF": "中非", "CG": "刚果(布)", "CH": "瑞士", "CI": "科特迪瓦", "CK": "库克群岛",
    "CL": "智利", "CM": "喀麦隆", "CN": "中国", "CO": "哥伦比亚", "CR": "哥斯达黎加",
    "CU": "古巴", "CV": "佛得角", "CW": "库拉索", "CX": "圣诞岛", "CY": "塞浦路斯",
    "CZ": "捷克", "DE": "德国", "DJ": "吉布提", "DK": "丹麦", "DM": "多米尼克",
    "DO": "多米尼加", "DZ": "阿尔及利亚", "EC": "厄瓜多尔", "EE": "爱沙尼亚", "EG": "埃及",
    "EH": "西撒哈拉", "ER": "厄立特里亚", "ES": "西班牙", "ET": "埃塞俄比亚", "FI": "芬兰",
    "FJ": "斐济", "FK": "福克兰群岛", "FM": "密克罗尼西亚", "FO": "法罗群岛", "FR": "法国",
    "GA": "加蓬", "GB": "英国", "GD": "格林纳达", "GE": "格鲁吉亚", "GF": "法属圭亚那",
    "GG": "根西岛", "GH": "加纳", "GI": "直布罗陀", "GL": "格陵兰", "GM": "冈比亚",
    "GN": "几内亚", "GP": "瓜德罗普", "GQ": "赤道几内亚", "GR": "希腊", "GS": "南乔治亚岛",
    "GT": "危地马拉", "GU": "关岛", "GW": "几内亚比绍", "GY": "圭亚那", "HK": "香港",
    "HM": "赫德岛", "HN": "洪都拉斯", "HR": "克罗地亚", "HT": "海地", "HU": "匈牙利",
    "ID": "印度尼西亚", "IE": "爱尔兰", "IL": "以色列", "IM": "马恩岛", "IN": "印度",
    "IO": "英属印度洋领地", "IQ": "伊拉克", "IR": "伊朗", "IS": "冰岛", "IT": "意大利",
    "JE": "泽西岛", "JM": "牙买加", "JO": "约旦", "JP": "日本", "KE": "肯尼亚",
    "KG": "吉尔吉斯斯坦", "KH": "柬埔寨", "KI": "基里巴斯", "KM": "科摩罗", "KN": "圣基茨和尼维斯",
    "KP": "朝鲜", "KR": "韩国", "KW": "科威特", "KY": "开曼群岛", "KZ": "哈萨克斯坦",
    "LA": "老挝", "LB": "黎巴嫩", "LC": "圣卢西亚", "LI": "列支敦士登", "LK": "斯里兰卡",
    "LR": "利比里亚", "LS": "莱索托", "LT": "立陶宛", "LU": "卢森堡", "LV": "拉脱维亚",
    "LY": "利比亚", "MA": "摩洛哥", "MC": "摩纳哥", "MD": "摩尔多瓦", "ME": "黑山",
    "MF": "法属圣马丁", "MG": "马达加斯加", "MH": "马绍尔群岛", "MK": "北马其顿", "ML": "马里",
    "MM": "缅甸", "MN": "蒙古", "MO": "澳门", "MP": "北马里亚纳群岛", "MQ": "马提尼克",
    "MR": "毛里塔尼亚", "MS": "蒙特塞拉特", "MT": "马耳他", "MU": "毛里求斯", "MV": "马尔代夫",
    "MW": "马拉维", "MX": "墨西哥", "MY": "马来西亚", "MZ": "莫桑比克", "NA": "纳米比亚",
    "NC": "新喀里多尼亚", "NE": "尼日尔", "NF": "诺福克岛", "NG": "尼日利亚", "NI": "尼加拉瓜",
    "NL": "荷兰", "NO": "挪威", "NP": "尼泊尔", "NR": "瑙鲁", "NU": "纽埃",
    "NZ": "新西兰", "OM": "阿曼", "PA": "巴拿马", "PE": "秘鲁", "PF": "法属波利尼西亚",
    "PG": "巴布亚新几内亚", "PH": "菲律宾", "PK": "巴基斯坦", "PL": "波兰", "PM": "圣皮埃尔和密克隆",
    "PN": "皮特凯恩群岛", "PR": "波多黎各", "PS": "巴勒斯坦", "PT": "葡萄牙", "PW": "帕劳",
    "PY": "巴拉圭", "QA": "卡塔尔", "RE": "留尼汪", "RO": "罗马尼亚", "RS": "塞尔维亚",
    "RU": "俄罗斯", "RW": "卢旺达", "SA": "沙特阿拉伯", "SB": "所罗门群岛", "SC": "塞舌尔",
    "SD": "苏丹", "SE": "瑞典", "SG": "新加坡", "SH": "圣赫勒拿", "SI": "斯洛文尼亚",
    "SJ": "斯瓦尔巴和扬马延", "SK": "斯洛伐克", "SL": "塞拉利昂", "SM": "圣马力诺", "SN": "塞内加尔",
    "SO": "索马里", "SR": "苏里南", "SS": "南苏丹", "ST": "圣多美和普林西比", "SV": "萨尔瓦多",
    "SX": "荷属圣马丁", "SY": "叙利亚", "SZ": "斯威士兰", "TC": "特克斯和凯科斯群岛", "TD": "乍得",
    "TF": "法属南部领地", "TG": "多哥", "TH": "泰国", "TJ": "塔吉克斯坦", "TK": "托克劳",
    "TL": "东帝汶", "TM": "土库曼斯坦", "TN": "突尼斯", "TO": "汤加", "TR": "土耳其",
    "TT": "特立尼达和多巴哥", "TV": "图瓦卢", "TW": "台湾", "TZ": "坦桑尼亚", "UA": "乌克兰",
    "UG": "乌干达", "UM": "美国本土外小岛屿", "US": "美国", "UY": "乌拉圭", "UZ": "乌兹别克斯坦",
    "VA": "梵蒂冈", "VC": "圣文森特和格林纳丁斯", "VE": "委内瑞拉", "VG": "英属维尔京群岛", "VI": "美属维尔京群岛",
    "VN": "越南", "VU": "瓦努阿图", "WF": "瓦利斯和富图纳", "WS": "萨摩亚", "YE": "也门",
    "YT": "马约特", "ZA": "南非", "ZM": "赞比亚", "ZW": "津巴布韦",
    "XK": "科索沃", "UK": "英国", "T1": "Tor", "UN": "未知", "XX": "未知",
}

_CN_NAME_TO_CODE: List[tuple] = sorted(
    [(cn, code) for code, cn in COUNTRY_CN_NAMES.items() if code not in ("UN", "XX", "UK", "T1") and len(cn) >= 2]
    + [("台灣", "TW"), ("澳門", "MO"), ("中國", "CN")],
    key=lambda x: (x[1] == "CN", -len(x[0])),
)
_AMBIGUOUS_2LETTER_CODES = {
    "SS", "WS", "MS", "ID", "AI", "TV", "IO", "IN", "IS", "AT", "AS", "BY",
    "DO", "ME", "SO", "TO", "BE", "AM", "PM", "NO", "AD", "LA", "ST", "CC",
    "CD", "GM", "MD", "MC", "MM", "MP", "MR", "MT", "MV", "NA", "NE", "PA",
    "PE", "PR", "PS", "RE", "SC", "SD", "SH", "SL", "SM", "SN", "SR", "TC",
    "TD", "TG", "TM", "TT", "VC", "VI", "UN", "XX",
}


def format_country_label(cc: str) -> str:
    code = (cc or "UN").strip().upper()
    if code == "UK":
        code = "GB"
    cn_name = COUNTRY_CN_NAMES.get(code, "未知")
    return f"{code}-{cn_name}"


def infer_country_code_from_name(name: str) -> str:
    """从节点名称中推断 ISO 国家代码（优先国旗 Emoji，其次中文国名，再次非歧义 2 字母代码）。"""
    if not name:
        return "UN"

    # 1. 国旗 Regional Indicator Emoji（如 🇺🇸 -> US）
    for i in range(len(name) - 1):
        c1, c2 = ord(name[i]), ord(name[i + 1])
        if 0x1F1E6 <= c1 <= 0x1F1FF and 0x1F1E6 <= c2 <= 0x1F1FF:
            code = chr(ord("A") + c1 - 0x1F1E6) + chr(ord("A") + c2 - 0x1F1E6)
            if code in COUNTRY_CN_NAMES and code not in ("UN", "XX"):
                return "GB" if code == "UK" else code

    # 2. 中文国家/地区名（按字长降序，防止“印度”抢先匹配“印度尼西亚”）
    for cn, code in _CN_NAME_TO_CODE:
        if cn in name:
            return code

    # 3. 独立的 2 字母大写国家代码（跳过易与协议/单位冲突的缩写如 SS/WS/MS/AI/TV 等）
    for m in re.finditer(r"(?<![A-Za-z])([A-Z]{2})(?![A-Za-z])", name):
        code = m.group(1)
        if code in COUNTRY_CN_NAMES and code not in _AMBIGUOUS_2LETTER_CODES:
            return "GB" if code == "UK" else code

    return "UN"


def is_cn_node(node: Dict[str, Any], country_code: str = "") -> bool:
    cc = (country_code or "").strip().upper()
    if cc == "CN":
        return True
    return infer_country_code_from_name(str(node.get("name") or "")) == "CN"


def is_unknown_country_code(country_code: str) -> bool:
    code = (country_code or "").strip().upper()
    return not code or code in ("UN", "XX") or code not in COUNTRY_CN_NAMES


def find_free_ports(count: int = 2) -> List[int]:
    ports = []
    sockets = []
    try:
        for _ in range(count):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", 0))
            ports.append(s.getsockname()[1])
            sockets.append(s)
    finally:
        for s in sockets:
            s.close()
    return ports


def decode_base64_flex(text: str) -> str:
    s = text.strip().replace("-", "+").replace("_", "/")
    pad = len(s) % 4
    if pad:
        s += "=" * (4 - pad)
    return base64.b64decode(s).decode("utf-8", errors="ignore")


def parse_uri_proxy(uri: str) -> Optional[Dict[str, Any]]:
    uri = uri.strip()
    if not uri or "://" not in uri:
        return None

    scheme, rest = uri.split("://", 1)
    scheme = scheme.lower()

    if scheme == "vmess":
        try:
            raw = json.loads(decode_base64_flex(rest))
            node: Dict[str, Any] = {
                "name": str(raw.get("ps") or f"vmess-{raw.get('add')}:{raw.get('port')}"),
                "type": "vmess",
                "server": str(raw.get("add", "")),
                "port": int(raw.get("port", 443)),
                "uuid": str(raw.get("id", "")),
                "alterId": int(raw.get("aid", 0)),
                "cipher": str(raw.get("scy") or "auto"),
                "tls": str(raw.get("tls", "")).lower() == "tls",
                "udp": True,
            }
            if raw.get("sni"):
                node["servername"] = str(raw["sni"])
            if raw.get("host"):
                node["headers"] = {"Host": str(raw["host"])}
            net = raw.get("net", "tcp")
            if net == "ws":
                node["network"] = "ws"
                node["ws-opts"] = {
                    "path": str(raw.get("path") or "/"),
                    "headers": {"Host": str(raw.get("host") or raw.get("add") or "")},
                }
            elif net == "grpc":
                node["network"] = "grpc"
                node["grpc-opts"] = {"grpc-service-name": str(raw.get("path") or "")}
            return node
        except Exception:
            return None

    if scheme == "trojan":
        parsed = urllib.parse.urlparse(uri)
        if not parsed.hostname or not parsed.port:
            return None
        qs = urllib.parse.parse_qs(parsed.query)
        node = {
            "name": urllib.parse.unquote(parsed.fragment) or f"trojan-{parsed.hostname}:{parsed.port}",
            "type": "trojan",
            "server": parsed.hostname,
            "port": int(parsed.port),
            "password": urllib.parse.unquote(parsed.username or ""),
            "udp": True,
            "skip-cert-verify": qs.get("allowInsecure", ["0"])[0] in ("1", "true"),
        }
        sni = qs.get("sni", qs.get("peer", [""]))[0]
        if sni:
            node["sni"] = sni
        if qs.get("type", ["tcp"])[0] == "ws":
            node["network"] = "ws"
            node["ws-opts"] = {"path": qs.get("path", ["/"])[0]}
        return node

    if scheme == "vless":
        parsed = urllib.parse.urlparse(uri)
        if not parsed.hostname or not parsed.port:
            return None
        qs = urllib.parse.parse_qs(parsed.query)
        security = qs.get("security", ["none"])[0]
        node = {
            "name": urllib.parse.unquote(parsed.fragment) or f"vless-{parsed.hostname}:{parsed.port}",
            "type": "vless",
            "server": parsed.hostname,
            "port": int(parsed.port),
            "uuid": urllib.parse.unquote(parsed.username or ""),
            "udp": True,
            "tls": security in ("tls", "reality"),
        }
        sni = qs.get("sni", [""])[0]
        if sni:
            node["servername"] = sni
        fp = qs.get("fp", [""])[0]
        if fp:
            node["client-fingerprint"] = fp
        pbk = qs.get("pbk", [""])[0]
        sid = qs.get("sid", [""])[0]
        if security == "reality" and pbk:
            node["reality-opts"] = {"public-key": pbk, "short-id": sid}
        return node

    if scheme == "ss":
        try:
            frag = ""
            body = uri[5:]
            if "#" in body:
                body, frag = body.split("#", 1)
                frag = urllib.parse.unquote(frag)
            if "@" in body:
                userinfo, hostpart = body.rsplit("@", 1)
                if ":" in userinfo:
                    method, password = userinfo.split(":", 1)
                    method = urllib.parse.unquote(method)
                    password = urllib.parse.unquote(password)
                else:
                    userinfo = decode_base64_flex(userinfo)
                    if ":" not in userinfo:
                        return None
                    method, password = userinfo.split(":", 1)
            else:
                decoded = decode_base64_flex(body)
                if "@" not in decoded:
                    return None
                userinfo, hostpart = decoded.rsplit("@", 1)
                if ":" not in userinfo:
                    return None
                method, password = userinfo.split(":", 1)

            parsed_host = urllib.parse.urlparse(f"http://{hostpart}")
            if not parsed_host.hostname or not parsed_host.port:
                return None
            return {
                "name": frag or f"ss-{parsed_host.hostname}:{parsed_host.port}",
                "type": "ss",
                "server": parsed_host.hostname,
                "port": int(parsed_host.port),
                "cipher": method,
                "password": password,
                "udp": True,
            }
        except Exception:
            return None

    if scheme in ("hysteria2", "hy2"):
        try:
            parsed = urllib.parse.urlparse(uri)
            if not parsed.hostname:
                return None
            port = int(parsed.port) if parsed.port else 443
            qs = urllib.parse.parse_qs(parsed.query)
            raw_pwd = urllib.parse.unquote(parsed.username or "")
            if parsed.password is not None:
                raw_pwd = f"{raw_pwd}:{urllib.parse.unquote(parsed.password)}"
            node = {
                "name": urllib.parse.unquote(parsed.fragment) or f"hy2-{parsed.hostname}:{port}",
                "type": "hysteria2",
                "server": parsed.hostname,
                "port": port,
                "password": raw_pwd,
            }
            sni = qs.get("sni", qs.get("peer", [""]))[0]
            if sni:
                node["sni"] = sni
            if qs.get("insecure", qs.get("allowInsecure", ["0"]))[0].lower() in ("1", "true"):
                node["skip-cert-verify"] = True
            obfs = qs.get("obfs", [""])[0]
            if obfs:
                node["obfs"] = obfs
            obfs_pwd = qs.get("obfs-password", [""])[0]
            if obfs_pwd:
                node["obfs-password"] = obfs_pwd
            mport = qs.get("mport", [""])[0]
            if mport:
                node["ports"] = mport
            pin = qs.get("pinSHA256", [""])[0]
            if pin:
                node["fingerprint"] = pin
            return node
        except Exception:
            return None

    if scheme == "tuic":
        try:
            parsed = urllib.parse.urlparse(uri)
            if not parsed.hostname or not parsed.port:
                return None
            qs = urllib.parse.parse_qs(parsed.query)
            node = {
                "name": urllib.parse.unquote(parsed.fragment) or f"tuic-{parsed.hostname}:{parsed.port}",
                "type": "tuic",
                "server": parsed.hostname,
                "port": int(parsed.port),
                "uuid": urllib.parse.unquote(parsed.username or ""),
                "password": urllib.parse.unquote(parsed.password or ""),
            }
            sni = qs.get("sni", [""])[0]
            if sni:
                node["sni"] = sni
            alpn = qs.get("alpn", [""])[0]
            if alpn:
                node["alpn"] = [a.strip() for a in alpn.split(",") if a.strip()]
            cc = qs.get("congestion_control", [""])[0]
            if cc:
                node["congestion-controller"] = cc
            udp_mode = qs.get("udp_relay_mode", [""])[0]
            if udp_mode:
                node["udp-relay-mode"] = udp_mode
            if qs.get("allow_insecure", qs.get("allowInsecure", qs.get("insecure", ["0"])))[0].lower() in ("1", "true"):
                node["skip-cert-verify"] = True
            if qs.get("disable_sni", ["0"])[0].lower() in ("1", "true"):
                node["disable-sni"] = True
            return node
        except Exception:
            return None

    if scheme in ("socks", "socks5", "socks5h"):
        try:
            parsed = urllib.parse.urlparse(uri)
            if not parsed.hostname or not parsed.port:
                return None
            qs = urllib.parse.parse_qs(parsed.query)
            username = urllib.parse.unquote(parsed.username) if parsed.username is not None else ""
            password = urllib.parse.unquote(parsed.password) if parsed.password is not None else ""
            if parsed.username is not None and parsed.password is None and scheme == "socks":
                try:
                    decoded_auth = decode_base64_flex(parsed.username)
                    if ":" in decoded_auth:
                        username, password = decoded_auth.split(":", 1)
                except Exception:
                    pass
            node = {
                "name": urllib.parse.unquote(parsed.fragment) or f"socks5-{parsed.hostname}:{parsed.port}",
                "type": "socks5",
                "server": parsed.hostname,
                "port": int(parsed.port),
                "udp": True,
            }
            if username:
                node["username"] = username
            if password:
                node["password"] = password
            if qs.get("tls", ["0"])[0].lower() in ("1", "true"):
                node["tls"] = True
            return node
        except Exception:
            return None

    if scheme in ("http", "https"):
        try:
            parsed = urllib.parse.urlparse(uri)
            if not parsed.hostname or not parsed.port:
                return None
            qs = urllib.parse.parse_qs(parsed.query)
            node = {
                "name": urllib.parse.unquote(parsed.fragment) or f"{scheme}-{parsed.hostname}:{parsed.port}",
                "type": "http",
                "server": parsed.hostname,
                "port": int(parsed.port),
            }
            if scheme == "https":
                node["tls"] = True
            if parsed.username is not None:
                node["username"] = urllib.parse.unquote(parsed.username)
            if parsed.password is not None:
                node["password"] = urllib.parse.unquote(parsed.password)
            sni = qs.get("sni", [""])[0]
            if sni:
                node["sni"] = sni
            if qs.get("insecure", qs.get("allowInsecure", ["0"]))[0].lower() in ("1", "true"):
                node["skip-cert-verify"] = True
            return node
        except Exception:
            return None

    return None


ALLOWED_PROXY_TYPES = {
    "vless", "vmess", "trojan", "ss", "hysteria2", "hy2", "tuic", "wireguard", "anytls",
}

SUPPORTED_SS_CIPHERS = {
    "aes-128-gcm", "aes-192-gcm", "aes-256-gcm",
    "chacha20-ietf-poly1305", "xchacha20-ietf-poly1305",
    "2022-blake3-aes-128-gcm", "2022-blake3-aes-256-gcm", "2022-blake3-chacha20-poly1305",
}
_SS2022_KEY_LEN = {
    "2022-blake3-aes-128-gcm": 16,
    "2022-blake3-aes-256-gcm": 32,
    "2022-blake3-chacha20-poly1305": 32,
}


def _is_truthy_flag(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(val, (int, float)):
        return val != 0
    return False


def _is_private_or_local_host(server: str) -> bool:
    host = server.strip().lower().strip("[]")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_reserved or ip.is_multicast
    except ValueError:
        return False


def is_valid_proxy_node(node: Dict[str, Any]) -> bool:
    """静态校验节点基础字段、加密算法与安全基线，剔除畸形或高风险明文/弱加密/跳过证书校验节点。"""
    if not isinstance(node, dict):
        return False

    server = node.get("server")
    if not isinstance(server, str) or not server.strip():
        return False
    if any(ord(c) < 32 or c.isspace() for c in server):
        return False
    if _is_private_or_local_host(server):
        return False

    try:
        port = int(node.get("port", 0))
    except (TypeError, ValueError):
        return False
    if not (1 <= port <= 65535):
        return False

    if _is_truthy_flag(node.get("skip-cert-verify")):
        return False

    ptype = str(node.get("type") or "").strip().lower()
    if ptype not in ALLOWED_PROXY_TYPES:
        return False

    if ptype == "ss":
        cipher = str(node.get("cipher") or "").strip().lower()
        if cipher not in SUPPORTED_SS_CIPHERS:
            return False
        password = node.get("password")
        if not isinstance(password, str) or not password:
            return False
        if cipher in _SS2022_KEY_LEN:
            req_len = _SS2022_KEY_LEN[cipher]
            for seg in password.split(":"):
                if not seg:
                    return False
                try:
                    raw_key = base64.b64decode(seg, validate=True)
                except Exception:
                    return False
                if len(raw_key) != req_len:
                    return False

    elif ptype in ("vmess", "vless", "tuic"):
        uuid = node.get("uuid")
        if not isinstance(uuid, str) or not uuid.strip() or any(ord(c) < 32 for c in uuid):
            return False
        if ptype == "vless":
            ropts = node.get("reality-opts")
            has_reality = isinstance(ropts, dict) and bool(ropts)
            if not _is_truthy_flag(node.get("tls")) and not has_reality:
                return False
            if isinstance(ropts, dict):
                sid = str(ropts.get("short-id") or "")
                if sid and (len(sid) > 16 or len(sid) % 2 != 0 or not all(c in "0123456789abcdefABCDEF" for c in sid)):
                    return False
        elif ptype == "vmess":
            vm_cipher = str(node.get("cipher") or "auto").strip().lower()
            if not _is_truthy_flag(node.get("tls")) and vm_cipher in ("none", "zero"):
                return False

    elif ptype in ("trojan", "hysteria2", "hy2"):
        password = node.get("password")
        if not isinstance(password, str) or not password:
            return False

    return True


def _proxy_fingerprint(node: Dict[str, Any]) -> str:
    """生成节点连接参数的归一化指纹（忽略名称），用于跨订阅/同订阅去重。"""
    normalized: Dict[str, Any] = {}
    for k, v in node.items():
        if k == "name":
            continue
        if k in ("server", "type") and isinstance(v, str):
            normalized[k] = v.strip().lower()
        elif k == "port":
            try:
                normalized[k] = int(v)
            except (TypeError, ValueError):
                normalized[k] = v
        else:
            normalized[k] = v
    return json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _parse_subscription_text(text: str) -> List[Dict[str, Any]]:
    collected: List[Dict[str, Any]] = []
    parsed_yaml = None
    try:
        parsed_yaml = yaml.safe_load(text)
    except Exception:
        parsed_yaml = None

    if isinstance(parsed_yaml, dict) and isinstance(parsed_yaml.get("proxies"), list):
        for p in parsed_yaml["proxies"]:
            if isinstance(p, dict) and p.get("name") and is_valid_proxy_node(p):
                collected.append(p)
    else:
        decoded = text
        if "://" not in text:
            try:
                decoded = decode_base64_flex(text)
            except Exception:
                decoded = text
        for line in decoded.splitlines():
            p = parse_uri_proxy(line)
            if p and is_valid_proxy_node(p):
                collected.append(p)
    return collected


def _dedup_and_rename_proxies(raw_proxies: List[Dict[str, Any]]) -> tuple:
    seen_fps = set()
    dup_count = 0
    seen_names: Dict[str, int] = {}
    used_names: set[str] = set()
    unique_proxies: List[Dict[str, Any]] = []
    name_to_fp: Dict[str, str] = {}
    for p in raw_proxies:
        fp = _proxy_fingerprint(p)
        if fp in seen_fps:
            dup_count += 1
            continue
        seen_fps.add(fp)

        base_name = re.sub(r"[\r\n]+", " ", str(p.get("name") or "")).strip() or "node"
        cnt = seen_names.get(base_name, 0) + 1
        final_name = base_name if cnt == 1 else f"{base_name}#{cnt}"
        while final_name in used_names:
            cnt += 1
            final_name = f"{base_name}#{cnt}"
        seen_names[base_name] = cnt
        used_names.add(final_name)
        p_copy = dict(p)
        p_copy["name"] = final_name
        unique_proxies.append(p_copy)
        name_to_fp[final_name] = fp

    return unique_proxies, dup_count, name_to_fp


def load_history(path: str) -> Dict[str, Any]:
    empty: Dict[str, Any] = {"version": 1, "subscriptions": {}, "nodes": {}}
    if not path or not os.path.isfile(path):
        return empty
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return empty
        subs = data.get("subscriptions")
        raw_nodes = data.get("nodes")
        merged_nodes: Dict[str, Any] = {}
        if isinstance(raw_nodes, dict):
            for k, entry in raw_nodes.items():
                if not isinstance(entry, dict) or not isinstance(entry.get("node"), dict):
                    continue
                fp = _proxy_fingerprint(entry["node"])
                if fp not in merged_nodes:
                    merged_nodes[fp] = entry
                else:
                    cur = merged_nodes[fp]
                    fs_cur = float(cur.get("first_seen") or 0.0)
                    fs_new = float(entry.get("first_seen") or 0.0)
                    if fs_new > 0 and (fs_cur <= 0 or fs_new < fs_cur):
                        cur["first_seen"] = fs_new
                    cur["last_ok"] = max(float(cur.get("last_ok") or 0.0), float(entry.get("last_ok") or 0.0))
                    cur["last_attempt"] = max(float(cur.get("last_attempt") or 0.0), float(entry.get("last_attempt") or 0.0))
                    cur["fail_count"] = min(int(cur.get("fail_count") or 0), int(entry.get("fail_count") or 0))
                    fok_cur = float(cur.get("last_filtered_ok") or 0.0)
                    fok_new = float(entry.get("last_filtered_ok") or 0.0)
                    if fok_new > fok_cur:
                        cur["last_filtered_ok"] = fok_new
                        if "last_latency_ms" in entry:
                            cur["last_latency_ms"] = entry["last_latency_ms"]
                        if "last_speed_kbps" in entry:
                            cur["last_speed_kbps"] = entry["last_speed_kbps"]
                    if not cur.get("country_code") and entry.get("country_code"):
                        cur["country_code"] = entry["country_code"]
        return {
            "version": 1,
            "subscriptions": subs if isinstance(subs, dict) else {},
            "nodes": merged_nodes,
        }
    except Exception as exc:
        print(f"警告：读取历史文件失败（{path}）：{exc}，将使用空历史重新初始化。")
        return empty


def save_history(path: str, history: Dict[str, Any]) -> str:
    content = json.dumps(history, ensure_ascii=False, indent=2)
    return _atomic_write_text(path, content)


def prune_history_section(
    section: Dict[str, Dict[str, Any]],
    now_ts: float,
    ttl_sec: float,
) -> int:
    if ttl_sec <= 0:
        return 0
    expired_keys = []
    for key, entry in section.items():
        if not isinstance(entry, dict):
            expired_keys.append(key)
            continue
        last_ok = float(entry.get("last_ok") or 0)
        first_seen = float(entry.get("first_seen") or now_ts)
        ref_ts = last_ok if last_ok > 0 else first_seen
        if (now_ts - ref_ts) > ttl_sec:
            expired_keys.append(key)
    for k in expired_keys:
        section.pop(k, None)
    return len(expired_keys)


def _format_ts(ts: float) -> str:
    if ts <= 0:
        return "从未成功"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def manage_subscription_history(
    history_path: str,
    list_subs: bool,
    remove_targets: List[str],
    prune_failed: bool,
    clear_all: bool,
) -> None:
    if not history_path:
        raise ValueError("历史功能已禁用（--history-file 为空），无法管理历史订阅。")

    history = load_history(history_path)
    subs: Dict[str, Dict[str, Any]] = history["subscriptions"]
    changed = False

    if clear_all:
        count = len(subs)
        subs.clear()
        changed = True
        print(f"已清空 {count} 个历史订阅链接。")
    else:
        if remove_targets:
            ordered = list(subs.keys())
            to_remove = []
            for raw_target in remove_targets:
                target = raw_target.strip()
                if not target:
                    continue
                if target.isdigit() and 1 <= int(target) <= len(ordered):
                    url = ordered[int(target) - 1]
                    if url not in to_remove:
                        to_remove.append(url)
                elif target in subs:
                    if target not in to_remove:
                        to_remove.append(target)
                else:
                    lower_t = target.lower()
                    matched = [u for u in ordered if lower_t in u.lower()]
                    if matched:
                        for u in matched:
                            if u not in to_remove:
                                to_remove.append(u)
                    else:
                        print(f"未匹配到历史订阅：{target}")

            for u in to_remove:
                subs.pop(u, None)
                changed = True
                print(f"已删除历史订阅：{u}")

        if prune_failed:
            failed_urls = [
                u for u, entry in subs.items()
                if isinstance(entry, dict) and int(entry.get("fail_count") or 0) > 0
            ]
            for u in failed_urls:
                subs.pop(u, None)
                changed = True
                print(f"已清理失败订阅：{u}")
            print(f"共清理 {len(failed_urls)} 个拉取失败的订阅链接。")

    if changed:
        saved_path = save_history(history_path, history)
        print(f"已更新历史库（{saved_path}），当前剩余订阅 {len(subs)} 个。")

    if list_subs:
        if not subs:
            print("当前历史库中没有保存的订阅链接。")
            return
        print(f"当前历史库中共有 {len(subs)} 个订阅链接：")
        for idx, (u, entry) in enumerate(subs.items(), start=1):
            last_ok = float(entry.get("last_ok") or 0) if isinstance(entry, dict) else 0.0
            fail_cnt = int(entry.get("fail_count") or 0) if isinstance(entry, dict) else 0
            print(f"  [{idx}] 失败次数={fail_cnt} | 最近成功={_format_ts(last_ok)} | {u}")


def fetch_and_parse_proxies(
    sub_urls: List[str],
    headers: Dict[str, str],
    sub_status_out: Optional[Dict[str, tuple]] = None,
    max_workers: int = 8,
    retries: int = 3,
    retry_delay: float = 1.5,
) -> List[Dict[str, Any]]:
    if not sub_urls:
        return []

    stop_event = threading.Event()
    total_attempts = max(1, retries + 1)

    def _fetch_one(url: str) -> tuple:
        attempt = 0
        while True:
            if stop_event.is_set():
                return url, False, [], "已取消"
            attempt += 1
            try:
                resp = requests.get(url, headers=headers, timeout=20)
                resp.raise_for_status()
                text = resp.text.strip()
                parsed = _parse_subscription_text(text)
                if parsed:
                    return url, True, parsed, ""
                return url, False, [], "未解析出有效节点"
            except requests.exceptions.HTTPError as exc:
                status = exc.response.status_code if exc.response is not None else None
                retryable = status is not None and (status in (408, 429) or status >= 500)
                if not retryable or attempt >= total_attempts:
                    return url, False, [], _classify_request_error(exc)
            except Exception as exc:
                if attempt >= total_attempts:
                    return url, False, [], _classify_request_error(exc)
            wait_sec = min(retry_delay * (2 ** (attempt - 1)), 10.0)
            if stop_event.wait(wait_sec):
                return url, False, [], "已取消"

    def _log_sub_outcome(url: str, ok: bool, parsed: List[Dict[str, Any]], err: str) -> None:
        if ok:
            print(f"  ✔ 订阅拉取成功（{len(parsed)} 个节点）：{url}")
        elif err == "未解析出有效节点":
            print(f"  ⚠ 订阅未解析出有效节点：{url}")
        else:
            print(f"  ✘ 订阅拉取失败：{url}（{err}）")

    results_by_url: Dict[str, tuple] = {}
    worker_n = max(1, min(max_workers, len(sub_urls)))
    if worker_n == 1:
        u, ok, parsed, err = _fetch_one(sub_urls[0])
        _log_sub_outcome(u, ok, parsed, err)
        results_by_url[u] = (ok, parsed, err)
    else:
        executor = ThreadPoolExecutor(max_workers=worker_n)
        try:
            pending = {executor.submit(_fetch_one, u) for u in sub_urls}
            while pending:
                done_futs, pending = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                for fut in done_futs:
                    u, ok, parsed, err = fut.result()
                    _log_sub_outcome(u, ok, parsed, err)
                    results_by_url[u] = (ok, parsed, err)
        except KeyboardInterrupt:
            stop_event.set()
            executor.shutdown(wait=False, cancel_futures=True)
            raise
        executor.shutdown(wait=True)

    collected: List[Dict[str, Any]] = []
    for url in sub_urls:
        ok, parsed, err = results_by_url.get(url, (False, [], "未知错误"))
        if ok:
            collected.extend(parsed)
        if sub_status_out is not None:
            sub_status_out[url] = (ok, len(parsed), err)

    unique_proxies, dup_count, _ = _dedup_and_rename_proxies(collected)
    if dup_count:
        print(f"已去除 {dup_count} 个重复节点。")

    return unique_proxies


def wait_for_controller(
    api_base: str,
    headers: Dict[str, str],
    timeout: float = 10.0,
    proc: Optional[subprocess.Popen] = None,
) -> bool:
    deadline = time.time() + timeout
    with requests.Session() as sess:
        sess.trust_env = False
        while time.time() < deadline:
            if proc is not None and proc.poll() is not None:
                return False
            try:
                r = sess.get(f"{api_base}/version", headers=headers, timeout=1.0)
                if r.status_code == 200:
                    return True
            except Exception:
                time.sleep(0.2)
    return False


def _is_html_payload(chunk: bytes) -> bool:
    head = chunk[:256].lstrip().lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html")


def _measure_download_speed_kbps(
    session: requests.Session,
    speed_url: str,
    timeout_sec: float,
    stop_event: Optional[threading.Event] = None,
    fallback_urls: Optional[List[str]] = None,
) -> Optional[float]:
    fb_list = DEFAULT_SPEED_FALLBACK_URLS if fallback_urls is None else fallback_urls
    candidates: List[str] = []
    for u in [speed_url] + list(fb_list):
        u_str = (u or "").strip()
        if u_str and u_str not in candidates:
            candidates.append(u_str)
    if not candidates:
        return None

    deadline = time.perf_counter() + max(timeout_sec, 1.0)
    range_headers = {"Range": f"bytes=0-{SPEED_TEST_MAX_BYTES - 1}"}

    for url in candidates:
        if stop_event and stop_event.is_set():
            return None
        remaining = deadline - time.perf_counter()
        if remaining < 1.0:
            break
        try:
            req_timeout = (min(remaining, 4.0), remaining)
            with session.get(url, stream=True, headers=range_headers, timeout=req_timeout) as r:
                if r.status_code >= 400:
                    continue
                ct = (r.headers.get("Content-Type") or "").lower()
                if "text/html" in ct or "application/xhtml" in ct:
                    continue
                total_bytes = 0
                is_first = True
                rejected = False
                dl_start = time.perf_counter()
                for chunk in r.iter_content(chunk_size=65536):
                    if stop_event and stop_event.is_set():
                        return None
                    if chunk:
                        if is_first:
                            is_first = False
                            if _is_html_payload(chunk):
                                rejected = True
                                break
                        total_bytes += len(chunk)
                    if total_bytes >= SPEED_TEST_MAX_BYTES or time.perf_counter() >= deadline:
                        break
                if rejected or total_bytes < SPEED_TEST_MIN_BYTES:
                    continue
                elapsed = max(time.perf_counter() - dl_start, 1e-3)
                return (total_bytes / 1024.0) / elapsed
        except Exception:
            continue
    return None


def _classify_request_error(exc: Exception) -> str:
    if isinstance(exc, requests.exceptions.Timeout):
        return "超时"
    if isinstance(exc, requests.exceptions.SSLError):
        return "TLS/SSL错误"
    if isinstance(exc, requests.exceptions.ProxyError):
        return "代理连接失败"
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "连接重置/中断"
    return type(exc).__name__


def _record_url_stat(
    stats: Optional[Dict[str, Any]],
    stats_lock: Optional[threading.Lock],
    url: str,
    ok: bool,
    reason: str = "",
) -> None:
    if stats is None:
        return

    def _update() -> None:
        entry = stats["urls"].setdefault(url, {"ok": 0, "fail": 0, "reasons": {}})
        if ok:
            entry["ok"] += 1
        else:
            entry["fail"] += 1
            if reason:
                entry["reasons"][reason] = entry["reasons"].get(reason, 0) + 1

    if stats_lock is not None:
        with stats_lock:
            _update()
    else:
        _update()


def _inc_stat(
    stats: Optional[Dict[str, Any]],
    stats_lock: Optional[threading.Lock],
    key: str,
) -> None:
    if stats is None:
        return
    if stats_lock is not None:
        with stats_lock:
            stats[key] = stats.get(key, 0) + 1
    else:
        stats[key] = stats.get(key, 0) + 1


def _parse_geoip_response(url: str, text: str) -> tuple:
    body = (text or "").strip()
    if not body:
        return "", ""
    cc = ""
    ip = ""
    if "cdn-cgi/trace" in url:
        for line in body.splitlines():
            if line.startswith("loc="):
                cc = line.split("=", 1)[1].strip().upper()
            elif line.startswith("ip="):
                ip = line.split("=", 1)[1].strip()
    elif body.startswith("{"):
        try:
            data = json.loads(body)
            if isinstance(data, dict):
                raw_cc = (
                    data.get("country_code")
                    or data.get("countryCode")
                    or data.get("cc")
                    or ""
                )
                if not raw_cc and isinstance(data.get("location"), dict):
                    raw_cc = (
                        data["location"].get("country_code")
                        or data["location"].get("countryCode")
                        or ""
                    )
                if not raw_cc:
                    cand_country = str(data.get("country") or "").strip()
                    if len(cand_country) == 2 and cand_country.isalpha() and cand_country.isascii():
                        raw_cc = cand_country
                cc = str(raw_cc).strip().upper()
                raw_ip = data.get("ip") or data.get("query") or ""
                ip = str(raw_ip).strip()
        except Exception:
            pass
    elif len(body) == 2 and body.isalpha() and body.isascii():
        cc = body.upper()
    if cc == "UK":
        cc = "GB"
    if not (len(cc) == 2 and cc.isalpha() and cc.isascii()):
        cc = ""
    return cc, ip


def _verify_country_multi_source(
    proxies: Dict[str, str],
    timeout_sec: float,
    geoip_urls: List[str],
    min_agree: int = DEFAULT_GEOIP_MIN_AGREE,
    cached_cf_cc: str = "",
    cached_cf_ip: str = "",
    stop_event: Optional[threading.Event] = None,
) -> tuple:
    urls = [u.strip() for u in geoip_urls if u.strip()] or list(DEFAULT_GEOIP_URLS)
    req_timeout = max(min(timeout_sec, 6.0), 2.5)
    source_results: Dict[str, str] = {}
    ip_addr = cached_cf_ip

    urls_to_fetch: List[str] = []
    for u in urls:
        label = urllib.parse.urlparse(u).netloc or u
        if "cdn-cgi/trace" in u and cached_cf_cc and not is_unknown_country_code(cached_cf_cc):
            source_results[u] = cached_cf_cc
        else:
            urls_to_fetch.append(u)

    def _fetch_geo(u: str):
        if stop_event and stop_event.is_set():
            return u, "", ""
        try:
            with requests.Session() as sess:
                sess.trust_env = False
                sess.proxies.update(proxies)
                r = sess.get(u, timeout=req_timeout)
                r.raise_for_status()
                body_text = r.content.decode("utf-8", errors="replace")
                cc, ip = _parse_geoip_response(u, body_text)
                return u, cc, ip
        except Exception:
            return u, "", ""

    if len(urls_to_fetch) == 1:
        outcomes = [_fetch_geo(urls_to_fetch[0])]
    elif urls_to_fetch:
        with ThreadPoolExecutor(max_workers=len(urls_to_fetch)) as geo_exec:
            outcomes = list(geo_exec.map(_fetch_geo, urls_to_fetch))
    else:
        outcomes = []

    for u, cc, ip in outcomes:
        if ip and not ip_addr:
            ip_addr = ip
        if cc and not is_unknown_country_code(cc):
            source_results[u] = cc

    valid_codes = list(source_results.values())
    req_agree = (len(urls) // 2 + 1) if min_agree <= 0 else max(1, min(min_agree, len(urls)))
    counts: Dict[str, int] = {}
    for code in valid_codes:
        counts[code] = counts.get(code, 0) + 1
    if counts:
        ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
        top_cc, top_cnt = ranked[0]
        second_cnt = ranked[1][1] if len(ranked) > 1 else 0
        if top_cnt >= req_agree:
            return top_cc, ip_addr, "ok", source_results
        if top_cnt > second_cnt:
            return top_cc, ip_addr, "low_confidence", source_results
        return "", ip_addr, "mismatch", source_results
    return "", ip_addr, "insufficient", source_results


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, float(v)))


def _compute_score_parts(
    probe_ok: int,
    probe_total: int,
    min_probe_ok: int,
    latency_ms: float,
    max_latency_ms: int,
    speed_kbps: Optional[float],
    min_speed_kbps: float,
    geo_top: int,
    geo_valid: int,
    geo_target: int,
    score_threshold: float = DEFAULT_SCORE_THRESHOLD,
) -> Dict[str, Any]:
    """综合打分（0~100）：probe 30% + latency 30% + speed 25% + geo 15%。

    各分项以原有阈值为锚点：恰好达标约 0.5~0.9 分；任一分项 < 0.25 时
    总分上限收紧到 threshold-1，防止单项极差被其他维度完全抵消。
    min_speed<=0 时跳过 speed 维度并重新归一化权重。
    """
    threshold = max(0.0, min(100.0, float(score_threshold)))
    probe_total_i = max(1, int(probe_total))
    probe_ok_i = max(0, min(int(probe_ok), probe_total_i))
    quorum = max(1, int(min_probe_ok))
    probe_part = _clamp01(0.5 * (probe_ok_i / probe_total_i) + 0.5 * min(probe_ok_i / quorum, 1.0))

    lat_anchor = float(max_latency_ms) if max_latency_ms and int(max_latency_ms) > 0 else 1000.0
    lat_val = max(1.0, float(latency_ms or lat_anchor))
    latency_part = _clamp01(0.5 + 0.25 * math.log2(lat_anchor / lat_val))

    geo_valid_i = max(0, int(geo_valid))
    geo_top_i = max(0, min(int(geo_top), geo_valid_i))
    geo_target_i = max(1, int(geo_target))
    if geo_valid_i > 0:
        geo_part = _clamp01(
            0.5 * min(geo_top_i / geo_target_i, 1.0)
            + 0.5 * (geo_top_i / geo_valid_i)
        )
    else:
        geo_part = 0.0

    parts: Dict[str, float] = {
        "probe": probe_part,
        "latency": latency_part,
        "geo": geo_part,
    }
    weights: Dict[str, float] = {"probe": 0.30, "latency": 0.30, "geo": 0.15}
    if min_speed_kbps and float(min_speed_kbps) > 0:
        if speed_kbps is None or float(speed_kbps) <= 0:
            speed_part = 0.0
        else:
            speed_part = _clamp01(
                0.5 + 0.5 * math.log10(float(speed_kbps) / float(min_speed_kbps))
            )
        parts["speed"] = speed_part
        weights["speed"] = 0.25

    total_weight = sum(weights.values()) or 1.0
    raw = 100.0 * sum(parts[k] * weights[k] for k in weights) / total_weight
    if any(parts[k] < 0.25 for k in weights):
        raw = min(raw, max(0.0, threshold - 1.0))
    total = round(max(0.0, min(100.0, raw)), 1)
    return {
        "score": total,
        "parts": {k: round(v, 3) for k, v in parts.items()},
        "pass": total >= threshold,
        "threshold": threshold,
    }


def _history_score(
    latency_ms: float,
    speed_kbps: float,
    fail_count: int,
    age_days: float,
    max_latency_ms: int,
    min_speed_kbps: float,
    last_score: Optional[float],
) -> float:
    """历史合并节点的排序分：优先用上次实测分，再按连续失败/年龄衰减。"""
    if last_score is not None and float(last_score) > 0:
        base = float(last_score)
    else:
        computed = _compute_score_parts(
            probe_ok=DEFAULT_MIN_PROBE_OK,
            probe_total=len(DEFAULT_PROBE_URLS),
            min_probe_ok=DEFAULT_MIN_PROBE_OK,
            latency_ms=latency_ms or max_latency_ms or 1000,
            max_latency_ms=max_latency_ms or 1000,
            speed_kbps=speed_kbps if speed_kbps and float(speed_kbps) > 0 else None,
            min_speed_kbps=min_speed_kbps,
            geo_top=3,
            geo_valid=3,
            geo_target=5,
        )
        base = float(computed["score"])
    fails = max(0, int(fail_count or 0))
    age = max(0.0, float(age_days or 0.0))
    return round(max(0.0, min(100.0, base * (0.92 ** fails) * (0.97 ** age))), 1)


def _validate_probe_response(url: str, status_code: int, body_text: str) -> Tuple[bool, str, str, str]:
    url_lower = url.lower()
    if "generate_204" in url_lower:
        if status_code == 204:
            return True, "", "", ""
        return False, f"HTTP {status_code}(非204)", "", ""
    if "cdn-cgi/trace" in url_lower:
        if status_code != 200:
            return False, f"HTTP {status_code}", "", ""
        cc = ""
        ip = ""
        for line in body_text.splitlines():
            sline = line.strip()
            if sline.startswith("loc="):
                cc = sline.split("=", 1)[1].strip().upper()
            elif sline.startswith("ip="):
                ip = sline.split("=", 1)[1].strip()
        if len(cc) == 2 and ip:
            return True, "", cc, ip
        return False, "trace响应异常", "", ""
    if "captive.apple.com" in url_lower:
        if status_code != 200:
            return False, f"HTTP {status_code}", "", ""
        if "success" in body_text.lower():
            return True, "", "", ""
        return False, "Apple响应异常", "", ""
    if "checkip.amazonaws.com" in url_lower:
        if status_code != 200:
            return False, f"HTTP {status_code}", "", ""
        cand = body_text.strip()
        try:
            ipaddress.ip_address(cand)
            return True, "", "", cand
        except ValueError:
            return False, "AWS IP响应异常", "", ""
    if "github.com/robots.txt" in url_lower:
        if status_code != 200:
            return False, f"HTTP {status_code}", "", ""
        if "user-agent" in body_text.lower():
            return True, "", "", ""
        return False, "GitHub响应异常", "", ""
    if 200 <= status_code < 300:
        return True, "", "", ""
    return False, f"HTTP {status_code}", "", ""


def probe_single_node(
    node: Dict[str, Any],
    group_name: str,
    api_base: str,
    api_headers: Dict[str, str],
    mixed_port: int,
    max_latency_ms: int,
    timeout_sec: float,
    probe_urls: Optional[List[str]] = None,
    min_speed_kbps: float = 0.0,
    speed_url: str = DEFAULT_SPEED_URL,
    speed_timeout_sec: float = 10.0,
    stats: Optional[Dict[str, Any]] = None,
    stats_lock: Optional[threading.Lock] = None,
    stop_event: Optional[threading.Event] = None,
    detail_out: Optional[Dict[str, Any]] = None,
    api_session: Optional[requests.Session] = None,
    geoip_urls: Optional[List[str]] = None,
    geoip_min_agree: int = DEFAULT_GEOIP_MIN_AGREE,
    min_probe_ok: int = DEFAULT_MIN_PROBE_OK,
    required_probe_url: str = DEFAULT_REQUIRED_PROBE_URL,
    score_threshold: float = DEFAULT_SCORE_THRESHOLD,
) -> Optional[Dict[str, Any]]:
    if detail_out is not None:
        detail_out["url_results"] = []

    if stop_event and stop_event.is_set():
        return None

    raw_name = node["name"]
    encoded_group = quote(group_name, safe="")
    urls = probe_urls or DEFAULT_PROBE_URLS

    def _switch_proxy_with_retry(sess: requests.Session) -> bool:
        api_to = max(timeout_sec, 5.0)
        for attempt in range(1, 4):
            if stop_event and stop_event.is_set():
                return False
            try:
                sel_resp = sess.put(
                    f"{api_base}/proxies/{encoded_group}",
                    headers=api_headers,
                    json={"name": raw_name},
                    timeout=api_to,
                )
                if sel_resp.status_code in (200, 204):
                    return True
            except Exception:
                pass
            if attempt < 3:
                if stop_event and stop_event.wait(0.1 * attempt):
                    return False
                elif not stop_event:
                    time.sleep(0.1 * attempt)
        return False

    if api_session is not None:
        switched = _switch_proxy_with_retry(api_session)
    else:
        with requests.Session() as tmp_api_sess:
            tmp_api_sess.trust_env = False
            switched = _switch_proxy_with_retry(tmp_api_sess)

    if not switched:
        if stop_event and stop_event.is_set():
            return None
        _inc_stat(stats, stats_lock, "api_switch_failed")
        if detail_out is not None:
            detail_out["reason"] = "内核切换失败"
        return None

    proxies = {
        "http": f"http://127.0.0.1:{mixed_port}",
        "https": f"http://127.0.0.1:{mixed_port}",
    }

    def _check_one_url(url: str):
        host = urllib.parse.urlparse(url).netloc or url
        if stop_event and stop_event.is_set():
            return url, host, None, "", "", ""
        with requests.Session() as sess:
            sess.trust_env = False
            sess.proxies.update(proxies)
            start = time.perf_counter()
            try:
                r = sess.get(url, timeout=timeout_sec, allow_redirects=False)
                elapsed_ms = int((time.perf_counter() - start) * 1000)
                body_text = r.content.decode("utf-8", errors="replace")
                ok, err_reason, cc, ip = _validate_probe_response(url, r.status_code, body_text)
                if not ok:
                    _record_url_stat(stats, stats_lock, url, False, err_reason)
                    return url, host, None, err_reason, "", ""
                _record_url_stat(stats, stats_lock, url, True)
                return url, host, elapsed_ms, "", cc, ip
            except Exception as exc:
                if stop_event and stop_event.is_set():
                    return url, host, None, "", "", ""
                err = _classify_request_error(exc)
                _record_url_stat(stats, stats_lock, url, False, err)
                return url, host, None, err, "", ""

    if len(urls) == 1:
        url_outcomes = [_check_one_url(urls[0])]
    else:
        with ThreadPoolExecutor(max_workers=len(urls)) as url_exec:
            url_outcomes = list(url_exec.map(_check_one_url, urls))

    if stop_event and stop_event.is_set():
        return None

    latencies: List[int] = []
    url_latencies: Dict[str, int] = {}
    country_code = ""
    ip_addr = ""

    for url, host, elapsed_ms, err, cc, ip in url_outcomes:
        if elapsed_ms is not None:
            latencies.append(elapsed_ms)
            url_latencies[url] = elapsed_ms
            if detail_out is not None:
                detail_out["url_results"].append((host, f"{elapsed_ms}ms"))
            if cc:
                country_code = cc
            if ip and (not ip_addr or "cdn-cgi/trace" in url):
                ip_addr = ip
        elif err and detail_out is not None:
            detail_out["url_results"].append((host, err))

    req_url = (required_probe_url or "").strip()
    enforce_req = bool(req_url and req_url in urls)

    if not latencies:
        if detail_out is not None:
            detail_out["reachable"] = False
            detail_out["reason"] = "全部测速网址均不可用"
        return None

    if enforce_req and req_url not in url_latencies:
        _inc_stat(stats, stats_lock, "required_url_failed")
        if detail_out is not None:
            detail_out["reachable"] = False
            req_host = urllib.parse.urlparse(req_url).netloc or req_url
            detail_out["reason"] = f"必过测速点不可用 ({req_host})"
        return None

    # 硬门槛通过（required 204 OK 且至少 1 个探测成功）→reachable，
    # 其余维度（probe 数、延迟、速度、GeoIP 一致性）全部进入打分
    if detail_out is not None:
        detail_out["reachable"] = True
        if country_code and len(country_code) == 2:
            detail_out["country_code"] = country_code

    sorted_lat = sorted(latencies)
    n_lat = len(sorted_lat)
    if n_lat % 2 == 1:
        median_latency_ms = sorted_lat[n_lat // 2]
    else:
        median_latency_ms = int(round((sorted_lat[n_lat // 2 - 1] + sorted_lat[n_lat // 2]) / 2))
    latency_anchor = int(max_latency_ms) if max_latency_ms and int(max_latency_ms) > 0 else int(timeout_sec * 1000) or 1000

    speed_kbps = 0.0
    speed_measured: Optional[float] = None
    if min_speed_kbps > 0 and speed_url:
        with requests.Session() as speed_sess:
            speed_sess.trust_env = False
            speed_sess.proxies.update(proxies)
            speed_measured = _measure_download_speed_kbps(speed_sess, speed_url, speed_timeout_sec, stop_event)
        if stop_event and stop_event.is_set():
            return None
        if speed_measured is None:
            _inc_stat(stats, stats_lock, "speed_failed")
        else:
            speed_kbps = round(float(speed_measured), 1)
            if speed_kbps < min_speed_kbps:
                if stats is not None:
                    if stats_lock is not None:
                        with stats_lock:
                            stats["speed_too_slow"] = stats.get("speed_too_slow", 0) + 1
                            stats.setdefault("speed_too_slow_kbps", []).append(round(float(speed_measured), 1))
                    else:
                        stats["speed_too_slow"] = stats.get("speed_too_slow", 0) + 1
                        stats.setdefault("speed_too_slow_kbps", []).append(round(float(speed_measured), 1))

    geo_list = geoip_urls if geoip_urls is not None else DEFAULT_GEOIP_URLS
    verified_cc, verified_ip, geo_status, geo_sources = _verify_country_multi_source(
        proxies=proxies,
        timeout_sec=timeout_sec,
        geoip_urls=geo_list,
        min_agree=geoip_min_agree,
        cached_cf_cc=country_code,
        cached_cf_ip=ip_addr,
        stop_event=stop_event,
    )
    if stop_event and stop_event.is_set():
        return None

    geo_counts: Dict[str, int] = {}
    for _code in geo_sources.values():
        _code_u = str(_code or "").strip().upper()
        if _code_u:
            geo_counts[_code_u] = geo_counts.get(_code_u, 0) + 1
    geo_valid = len(geo_sources)
    geo_top = 0
    geo_second = 0
    if geo_counts:
        _ranked = sorted(geo_counts.items(), key=lambda kv: kv[1], reverse=True)
        geo_top = int(_ranked[0][1])
        geo_second = int(_ranked[1][1]) if len(_ranked) > 1 else 0
    geo_floor = min(3, max(1, len(geo_list)))

    if geo_status == "mismatch" or (geo_counts and geo_top > 0 and geo_top == geo_second) or geo_top < geo_floor:
        if geo_status == "mismatch" or geo_top == geo_second:
            _inc_stat(stats, stats_lock, "country_mismatch")
            if detail_out is not None:
                detail_str = ", ".join(f"{h}={c}" for h, c in geo_sources.items())
                detail_out["reason"] = f"多源国家检测平局/不一致 ({detail_str})"
        else:
            _inc_stat(stats, stats_lock, "country_insufficient")
            if detail_out is not None:
                detail_out["reason"] = f"多源国家检测置信不足 (top={geo_top} valid={geo_valid} floor={geo_floor})"
        return None

    country_code = verified_cc
    if verified_ip:
        ip_addr = verified_ip
    if detail_out is not None:
        detail_out["country_code"] = country_code

    geo_target = (len(geo_list) // 2 + 1) if geoip_min_agree <= 0 else max(1, min(geoip_min_agree, len(geo_list)))
    scored = _compute_score_parts(
        probe_ok=len(latencies),
        probe_total=len(urls),
        min_probe_ok=min_probe_ok,
        latency_ms=median_latency_ms,
        max_latency_ms=latency_anchor,
        speed_kbps=speed_measured,
        min_speed_kbps=min_speed_kbps,
        geo_top=geo_top,
        geo_valid=geo_valid,
        geo_target=geo_target,
        score_threshold=score_threshold,
    )
    result = {
        "raw_name": raw_name,
        "latency_ms": int(median_latency_ms),
        "url_latencies": url_latencies,
        "speed_kbps": speed_kbps,
        "country_code": country_code,
        "ip": ip_addr,
        "node": node,
        "score": float(scored["score"]),
        "score_parts": dict(scored["parts"]),
        "score_pass": bool(scored["pass"]),
        "probe_ok_count": len(latencies),
        "probe_total": len(urls),
        "geo_agree_count": geo_top,
        "geo_valid_count": geo_valid,
    }
    if detail_out is not None:
        detail_out["score"] = float(scored["score"])
        detail_out["score_parts"] = dict(scored["parts"])
        detail_out["score_pass"] = bool(scored["pass"])
        detail_out["probe_ok_count"] = len(latencies)
        detail_out["geo_agree_count"] = geo_top
        if not scored["pass"]:
            _p = scored["parts"]
            _sp = f" speed={_p['speed']:.2f}" if "speed" in _p else ""
            detail_out["reason"] = (
                f"分数未达线 {scored['score']:.1f} < {scored['threshold']:g} "
                f"(probe={_p.get('probe', 0):.2f} latency={_p.get('latency', 0):.2f}{_sp} geo={_p.get('geo', 0):.2f})"
            )
    return result


def _node_score_sort_key(item: Dict[str, Any]) -> tuple:
    return (
        1 if item.get("from_history") else 0,
        -float(item.get("score") or 0.0),
        int(item.get("latency_ms") or 0),
        -float(item.get("speed_kbps") or 0.0),
        str(item.get("raw_name") or ""),
    )


def build_final_config(
    valid_results: List[Dict[str, Any]],
    max_latency_ms: int,
    client_mixed_port: int,
    max_nodes: int = 1000,
) -> Dict[str, Any]:
    filtered_items = [
        item for item in valid_results
        if str(item.get("country_code") or "").strip().upper() != "CN"
        and not is_unknown_country_code(str(item.get("country_code") or ""))
    ]
    filtered_items.sort(key=_node_score_sort_key)
    if max_nodes > 0:
        filtered_items = filtered_items[:max_nodes]

    final_proxies: List[Dict[str, Any]] = []
    by_country: Dict[str, List[str]] = {}
    all_valid_names: List[str] = []

    for idx, item in enumerate(filtered_items, start=1):
        cc = str(item.get("country_code") or "").strip().upper()
        cc_label = format_country_label(cc)
        lat = item["latency_ms"]
        spd = float(item.get("speed_kbps") or 0.0)
        clean_origin = item["raw_name"]
        speed_part = f" {int(round(spd))}KB/s |" if spd > 0 else ""
        score_part = f" S{float(item.get('score') or 0):.0f} |" if item.get("score") is not None else ""
        new_name = f"[{cc_label}] {lat}ms |{speed_part}{score_part} {clean_origin} #{idx}"

        p = dict(item["node"])
        p["name"] = new_name
        final_proxies.append(p)
        all_valid_names.append(new_name)
        by_country.setdefault(cc_label, []).append(new_name)

    countries = sorted(by_country.keys())
    country_group_names = [f"{cc_label}-可用" for cc_label in countries]
    health_url = "https://www.gstatic.com/generate_204"

    proxy_groups: List[Dict[str, Any]] = [
        {
            "name": "可用组",
            "type": "select",
            "proxies": ["故障转移(速度优先)", "手动选国家", "全节点自动", "手动选节点"] + country_group_names,
        },
        {
            "name": "故障转移(速度优先)",
            "type": "fallback",
            "proxies": all_valid_names,
            "url": FALLBACK_HEALTH_URL,
            "expected-status": "204",
            "interval": FALLBACK_INTERVAL_SEC,
            "max-failed-times": 1,
            "timeout": FALLBACK_TIMEOUT_MS,
            "lazy": True,
        },
        {
            "name": "手动选国家",
            "type": "select",
            "proxies": country_group_names,
        },
        {
            "name": "全节点自动",
            "type": "url-test",
            "proxies": all_valid_names,
            "url": health_url,
            "expected-status": "204",
            "interval": 120,
            "tolerance": 50,
            "timeout": max_latency_ms,
            "lazy": True,
        },
        {
            "name": "手动选节点",
            "type": "select",
            "proxies": all_valid_names,
        },
    ]

    for cc_label in countries:
        g_name = f"{cc_label}-可用"
        proxy_groups.append(
            {
                "name": g_name,
                "type": "fallback",
                "proxies": by_country[cc_label],
                "url": FALLBACK_HEALTH_URL,
                "expected-status": "204",
                "interval": FALLBACK_INTERVAL_SEC,
                "max-failed-times": 1,
                "timeout": FALLBACK_TIMEOUT_MS,
                "lazy": True,
            }
        )

    return {
        "mixed-port": client_mixed_port,
        "allow-lan": True,
        "bind-address": "*",
        "mode": "rule",
        "log-level": "warning",
        "external-controller": ":9090",
        "dns": {
            "enable": True,
            "ipv6": False,
            "enhanced-mode": "fake-ip",
            "nameserver": ["223.5.5.5", "119.29.29.29"],
            "fallback": ["https://1.1.1.1/dns-query", "https://8.8.8.8/dns-query"],
        },
        "proxies": final_proxies,
        "proxy-groups": proxy_groups,
        "rules": [
            "GEOIP,CN,DIRECT",
            "MATCH,可用组",
        ],
    }


def _extract_country_code_from_labeled_proxy(p: Dict[str, Any]) -> str:
    name = str(p.get("name") or "")
    m = re.match(r"^\[([A-Za-z]{2})-", name)
    if m:
        return m.group(1).upper()
    return infer_country_code_from_name(name)


def build_country_configs(
    final_cfg: Dict[str, Any],
    max_latency_ms: int,
    client_mixed_port: int,
) -> Dict[str, Dict[str, Any]]:
    by_cc: Dict[str, List[Dict[str, Any]]] = {}
    for p in final_cfg.get("proxies", []):
        if not isinstance(p, dict):
            continue
        cc = _extract_country_code_from_labeled_proxy(p)
        if cc == "CN" or is_unknown_country_code(cc):
            continue
        by_cc.setdefault(cc, []).append(dict(p))

    health_url = "https://www.gstatic.com/generate_204"
    result: Dict[str, Dict[str, Any]] = {}
    for cc in sorted(by_cc.keys()):
        c_proxies = by_cc[cc]
        c_names = [p["name"] for p in c_proxies]
        result[cc] = {
            "mixed-port": client_mixed_port,
            "allow-lan": True,
            "bind-address": "*",
            "mode": "rule",
            "log-level": "warning",
            "external-controller": ":9090",
            "dns": dict(final_cfg.get("dns") or {}),
            "proxies": c_proxies,
            "proxy-groups": [
                {
                    "name": "可用组",
                    "type": "select",
                    "proxies": ["故障转移(速度优先)", "自动选最低延迟", "手动选节点"],
                },
                {
                    "name": "故障转移(速度优先)",
                    "type": "fallback",
                    "proxies": c_names,
                    "url": FALLBACK_HEALTH_URL,
                    "expected-status": "204",
                    "interval": FALLBACK_INTERVAL_SEC,
                    "max-failed-times": 1,
                    "timeout": FALLBACK_TIMEOUT_MS,
                    "lazy": True,
                },
                {
                    "name": "自动选最低延迟",
                    "type": "url-test",
                    "proxies": c_names,
                    "url": health_url,
                    "expected-status": "204",
                    "interval": 120,
                    "tolerance": 50,
                    "timeout": max_latency_ms,
                    "lazy": True,
                },
                {
                    "name": "手动选节点",
                    "type": "select",
                    "proxies": c_names,
                },
            ],
            "rules": [
                "GEOIP,CN,DIRECT",
                "MATCH,可用组",
            ],
        }
    return result


def write_country_configs(
    country_out_dir: str,
    country_cfgs: Dict[str, Dict[str, Any]],
) -> List[tuple]:
    dir_abs = os.path.abspath(country_out_dir)
    os.makedirs(dir_abs, exist_ok=True)
    for fn in os.listdir(dir_abs):
        if (fn.startswith("mihomo_filtered_") and fn.endswith(".yaml")) or (fn.startswith("v2rayn_filtered_") and fn.endswith(".txt")):
            try:
                os.remove(os.path.join(dir_abs, fn))
            except OSError:
                pass
    written: List[tuple] = []
    for cc, cfg in country_cfgs.items():
        cc_label = format_country_label(cc)
        fname = f"mihomo_filtered_{cc}.yaml"
        fpath = os.path.join(dir_abs, fname)
        yaml_str = dump_yaml_no_alias(cfg)
        _atomic_write_text(fpath, yaml_str)
        written.append((cc, fname, fpath, yaml_str, f"YAML 订阅（{cc_label}）"))

        v2_b64 = build_v2rayn_subscription(cfg.get("proxies", []))
        if v2_b64:
            v2_fname = f"v2rayn_filtered_{cc}.txt"
            v2_fpath = os.path.join(dir_abs, v2_fname)
            _atomic_write_text(v2_fpath, v2_b64)
            written.append((cc, v2_fname, v2_fpath, v2_b64, f"Base64 订阅（{cc_label} v2rayN）"))
    return written


def _collect_country_files_from_dir(country_out_dir: str) -> Dict[str, tuple]:
    collected: Dict[str, tuple] = {}
    if not country_out_dir or not os.path.isdir(country_out_dir):
        return collected
    for fn in sorted(os.listdir(country_out_dir)):
        m_yaml = re.match(r"^mihomo_filtered_([A-Za-z]{2})\.yaml$", fn)
        m_txt = re.match(r"^v2rayn_filtered_([A-Za-z]{2})\.txt$", fn)
        if m_yaml:
            cc = m_yaml.group(1).upper()
            label = f"YAML 订阅（{format_country_label(cc)}）"
        elif m_txt:
            cc = m_txt.group(1).upper()
            label = f"Base64 订阅（{format_country_label(cc)} v2rayN）"
        else:
            continue
        fpath = os.path.join(country_out_dir, fn)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
            if content.strip():
                collected[fn] = (cc, content, label)
        except Exception:
            pass
    return collected


def build_unfiltered_config(
    proxies: List[Dict[str, Any]],
    max_latency_ms: int,
    client_mixed_port: int,
    country_map: Optional[Dict[str, str]] = None,
    max_nodes: int = 1000,
) -> Dict[str, Any]:
    all_proxies: List[Dict[str, Any]] = []
    all_names: List[str] = []
    by_country: Dict[str, List[str]] = {}
    cmap = country_map or {}
    seen_names: Dict[str, int] = {}
    used_names: set[str] = set()

    for orig_p in proxies:
        orig_name = orig_p["name"]
        cc = (cmap.get(orig_name) or "").strip().upper()
        if not cc or cc in ("UN", "XX"):
            cc = infer_country_code_from_name(orig_name)
        if cc == "CN" or is_unknown_country_code(cc):
            continue
        if max_nodes > 0 and len(all_proxies) >= max_nodes:
            break
        p = dict(orig_p)
        cc_label = format_country_label(cc)
        base_labeled = f"[{cc_label}] {orig_name}"
        cnt = seen_names.get(base_labeled, 0) + 1
        new_name = base_labeled if cnt == 1 else f"{base_labeled}#{cnt}"
        while new_name in used_names:
            cnt += 1
            new_name = f"{base_labeled}#{cnt}"
        seen_names[base_labeled] = cnt
        used_names.add(new_name)
        p["name"] = new_name
        all_proxies.append(p)
        all_names.append(new_name)
        by_country.setdefault(cc_label, []).append(new_name)

    countries = sorted(by_country.keys())
    country_group_names = [f"{cc_label}-全部" for cc_label in countries]
    health_url = "https://www.gstatic.com/generate_204"

    proxy_groups: List[Dict[str, Any]] = [
        {
            "name": "全部节点",
            "type": "select",
            "proxies": ["故障转移(速度优先)", "手动选国家", "全节点自动", "手动选节点"] + country_group_names,
        },
        {
            "name": "故障转移(速度优先)",
            "type": "fallback",
            "proxies": all_names,
            "url": FALLBACK_HEALTH_URL,
            "expected-status": "204",
            "interval": FALLBACK_INTERVAL_SEC,
            "max-failed-times": 1,
            "timeout": FALLBACK_TIMEOUT_MS,
            "lazy": True,
        },
        {
            "name": "手动选国家",
            "type": "select",
            "proxies": country_group_names,
        },
        {
            "name": "全节点自动",
            "type": "url-test",
            "proxies": all_names,
            "url": health_url,
            "expected-status": "204",
            "interval": 120,
            "tolerance": 50,
            "timeout": max_latency_ms,
            "lazy": True,
        },
        {
            "name": "手动选节点",
            "type": "select",
            "proxies": all_names,
        },
    ]

    for cc_label in countries:
        proxy_groups.append(
            {
                "name": f"{cc_label}-全部",
                "type": "fallback",
                "proxies": by_country[cc_label],
                "url": FALLBACK_HEALTH_URL,
                "expected-status": "204",
                "interval": FALLBACK_INTERVAL_SEC,
                "max-failed-times": 1,
                "timeout": FALLBACK_TIMEOUT_MS,
                "lazy": True,
            }
        )

    return {
        "mixed-port": client_mixed_port,
        "allow-lan": True,
        "bind-address": "*",
        "mode": "rule",
        "log-level": "warning",
        "external-controller": ":9090",
        "dns": {
            "enable": True,
            "ipv6": False,
            "enhanced-mode": "fake-ip",
            "nameserver": ["223.5.5.5", "119.29.29.29"],
            "fallback": ["https://1.1.1.1/dns-query", "https://8.8.8.8/dns-query"],
        },
        "proxies": all_proxies,
        "proxy-groups": proxy_groups,
        "rules": [
            "GEOIP,CN,DIRECT",
            "MATCH,全部节点",
        ],
    }


def _format_host(server: str) -> str:
    s = server.strip()
    if ":" in s and not s.startswith("["):
        return f"[{s}]"
    return s


def _append_transport_params(params: Dict[str, str], node: Dict[str, Any]) -> None:
    net = str(node.get("network") or "tcp").lower()
    if net == "ws":
        ws_opts = node.get("ws-opts") or {}
        if ws_opts.get("path"):
            params["path"] = str(ws_opts["path"])
        ws_headers = ws_opts.get("headers") or node.get("headers") or {}
        if ws_headers.get("Host"):
            params["host"] = str(ws_headers["Host"])
    elif net == "grpc":
        grpc_opts = node.get("grpc-opts") or {}
        if grpc_opts.get("grpc-service-name"):
            params["serviceName"] = str(grpc_opts["grpc-service-name"])


def proxy_to_uri(node: Dict[str, Any]) -> Optional[str]:
    """将 Mihomo 节点字典转换为 v2rayN 兼容的分享链接（ss / vmess / vless / trojan / hysteria2 / tuic / socks5 / http）。"""
    ptype = str(node.get("type") or "").lower()
    server = str(node.get("server") or "").strip()
    port = node.get("port")
    if not ptype or not server or not port:
        return None
    try:
        port_int = int(port)
    except (TypeError, ValueError):
        return None

    name = str(node.get("name") or f"{ptype}-{server}:{port_int}")
    frag = quote(name, safe="")
    host = _format_host(server)

    if ptype == "ss":
        cipher = str(node.get("cipher") or "")
        password = str(node.get("password") or "")
        if not cipher:
            return None
        if cipher.startswith("2022-"):
            userinfo = f"{quote(cipher, safe='')}:{quote(password, safe='')}"
        else:
            userinfo = base64.urlsafe_b64encode(f"{cipher}:{password}".encode("utf-8")).decode("ascii").rstrip("=")
        return f"ss://{userinfo}@{host}:{port_int}#{frag}"

    if ptype == "vmess":
        net = str(node.get("network") or "tcp").lower()
        ws_opts = node.get("ws-opts") or {}
        grpc_opts = node.get("grpc-opts") or {}
        ws_headers = ws_opts.get("headers") or node.get("headers") or {}
        vmess_obj: Dict[str, Any] = {
            "v": "2",
            "ps": name,
            "add": server,
            "port": str(port_int),
            "id": str(node.get("uuid") or ""),
            "aid": str(int(node.get("alterId", 0))),
            "scy": str(node.get("cipher") or "auto"),
            "net": net,
            "type": "none",
            "host": str(ws_headers.get("Host") or "") if net == "ws" else "",
            "path": str(ws_opts.get("path") or "/") if net == "ws" else (str(grpc_opts.get("grpc-service-name") or "") if net == "grpc" else ""),
            "tls": "tls" if node.get("tls") else "",
        }
        if node.get("servername"):
            vmess_obj["sni"] = str(node["servername"])
        encoded = base64.b64encode(json.dumps(vmess_obj, ensure_ascii=False).encode("utf-8")).decode("ascii")
        return f"vmess://{encoded}"

    if ptype == "vless":
        uuid = quote(str(node.get("uuid") or ""), safe="")
        net = str(node.get("network") or "tcp").lower()
        reality_opts = node.get("reality-opts") or {}
        params: Dict[str, str] = {"type": net, "encryption": "none"}
        if reality_opts.get("public-key"):
            params["security"] = "reality"
            params["pbk"] = str(reality_opts["public-key"])
            if reality_opts.get("short-id"):
                params["sid"] = str(reality_opts["short-id"])
        elif node.get("tls"):
            params["security"] = "tls"
        else:
            params["security"] = "none"

        sni = node.get("servername") or node.get("sni")
        if sni:
            params["sni"] = str(sni)
        if node.get("client-fingerprint"):
            params["fp"] = str(node["client-fingerprint"])
        if node.get("flow"):
            params["flow"] = str(node["flow"])
        _append_transport_params(params, node)
        qs = urllib.parse.urlencode(params)
        return f"vless://{uuid}@{host}:{port_int}?{qs}#{frag}"

    if ptype == "trojan":
        password = quote(str(node.get("password") or ""), safe="")
        params = {}
        sni = node.get("sni") or node.get("servername")
        if sni:
            params["sni"] = str(sni)
        if node.get("skip-cert-verify"):
            params["allowInsecure"] = "1"
        net = str(node.get("network") or "tcp").lower()
        if net != "tcp":
            params["type"] = net
            _append_transport_params(params, node)
        qs = urllib.parse.urlencode(params)
        return f"trojan://{password}@{host}:{port_int}?{qs}#{frag}" if qs else f"trojan://{password}@{host}:{port_int}#{frag}"

    if ptype in ("hysteria2", "hy2"):
        password = quote(str(node.get("password") or ""), safe="")
        params = {}
        if node.get("sni"):
            params["sni"] = str(node["sni"])
        if node.get("skip-cert-verify"):
            params["insecure"] = "1"
        if node.get("obfs"):
            params["obfs"] = str(node["obfs"])
        if node.get("obfs-password"):
            params["obfs-password"] = str(node["obfs-password"])
        if node.get("ports"):
            params["mport"] = str(node["ports"])
        if node.get("fingerprint"):
            params["pinSHA256"] = str(node["fingerprint"])
        qs = urllib.parse.urlencode(params)
        return f"hysteria2://{password}@{host}:{port_int}?{qs}#{frag}" if qs else f"hysteria2://{password}@{host}:{port_int}#{frag}"

    if ptype == "tuic":
        uuid = quote(str(node.get("uuid") or ""), safe="")
        password = quote(str(node.get("password") or ""), safe="")
        params = {}
        if node.get("sni"):
            params["sni"] = str(node["sni"])
        if isinstance(node.get("alpn"), list) and node["alpn"]:
            params["alpn"] = ",".join(str(a) for a in node["alpn"])
        if node.get("congestion-controller"):
            params["congestion_control"] = str(node["congestion-controller"])
        if node.get("udp-relay-mode"):
            params["udp_relay_mode"] = str(node["udp-relay-mode"])
        if node.get("skip-cert-verify"):
            params["allow_insecure"] = "1"
        if node.get("disable-sni"):
            params["disable_sni"] = "1"
        qs = urllib.parse.urlencode(params)
        return f"tuic://{uuid}:{password}@{host}:{port_int}?{qs}#{frag}" if qs else f"tuic://{uuid}:{password}@{host}:{port_int}#{frag}"

    if ptype in ("socks5", "socks"):
        username = str(node.get("username") or "")
        password = str(node.get("password") or "")
        auth = f"{quote(username, safe='')}:{quote(password, safe='')}@" if (username or password) else ""
        return f"socks5://{auth}{host}:{port_int}#{frag}"

    if ptype in ("http", "https"):
        scheme_out = "https" if (ptype == "https" or node.get("tls")) else "http"
        username = str(node.get("username") or "")
        password = str(node.get("password") or "")
        auth = f"{quote(username, safe='')}:{quote(password, safe='')}@" if (username or password) else ""
        return f"{scheme_out}://{auth}{host}:{port_int}#{frag}"

    return None


def build_v2rayn_subscription(proxies: List[Dict[str, Any]]) -> str:
    uris = [u for u in (proxy_to_uri(p) for p in proxies) if u]
    raw_text = "\n".join(uris)
    return base64.b64encode(raw_text.encode("utf-8")).decode("ascii")


def _atomic_write_text(path: str, content: str) -> str:
    abs_path = os.path.abspath(path)
    parent = os.path.dirname(abs_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{abs_path}.tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp_path, abs_path)
    return abs_path


def _normalize_gh_proxy(gh_proxy: str) -> str:
    prefix = (gh_proxy or "").strip().rstrip("/")
    if not prefix:
        return ""
    if not (prefix.startswith("http://") or prefix.startswith("https://")):
        prefix = f"https://{prefix}"
    return prefix


def _build_github_api_base(gh_proxy: str) -> str:
    prefix = _normalize_gh_proxy(gh_proxy)
    return f"{prefix}/{GITHUB_API}" if prefix else GITHUB_API


def push_to_gist(
    yaml_content: str,
    filename: str = "profile.yaml",
    gist_id: str = "",
    token: str = "",
    description: str = "Auto-updated Mihomo profile",
    public: bool = False,
    extra_files: Optional[Dict[str, str]] = None,
    retries: int = 3,
    retry_delay: float = 2.0,
    gh_proxy: Optional[str] = None,
) -> Dict[str, Any]:
    token = (token or os.environ.get("GITHUB_TOKEN", "")).strip()
    if not token:
        raise ValueError("缺少 GITHUB_TOKEN 环境变量")

    gist_id = (gist_id or os.environ.get("GIST_ID", "")).strip()
    raw_proxy = os.environ.get("GH_PROXY", "") if gh_proxy is None else gh_proxy
    api_base = _build_github_api_base(raw_proxy)

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    files_payload: Dict[str, Dict[str, str]] = {
        filename: {"content": yaml_content},
    }
    if extra_files:
        for fname, fcontent in extra_files.items():
            if fname and fcontent:
                files_payload[fname] = {"content": fcontent}

    payload: Dict[str, Any] = {
        "description": description,
        "files": files_payload,
    }
    if not gist_id:
        payload["public"] = public

    total_attempts = max(1, retries + 1)
    for attempt in range(1, total_attempts + 1):
        try:
            if gist_id:
                resp = requests.patch(
                    f"{api_base}/gists/{gist_id}",
                    headers=headers,
                    json=payload,
                    timeout=120,
                )
            else:
                resp = requests.post(
                    f"{api_base}/gists",
                    headers=headers,
                    json=payload,
                    timeout=120,
                )

            if resp.status_code >= 400:
                resp.raise_for_status()

            data = resp.json()
            resp_files = data.get("files", {})
            raw_urls = {k: v.get("raw_url") for k, v in resp_files.items() if isinstance(v, dict)}
            return {
                "id": data.get("id"),
                "html_url": data.get("html_url"),
                "raw_url": raw_urls.get(filename),
                "raw_urls": raw_urls,
            }
        except requests.exceptions.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            body_preview = ""
            if exc.response is not None and exc.response.text:
                body_preview = exc.response.text.strip().replace("\r", " ").replace("\n", " ")[:300]
            retryable = status is not None and (status in (408, 429) or status >= 500)
            if not retryable or attempt >= total_attempts:
                if body_preview:
                    print(f"  Gist 推送失败：HTTP {status} | {body_preview}")
                raise
            wait_sec = min(retry_delay * (2 ** (attempt - 1)), 15.0)
            print(f"  Gist 推送失败（第 {attempt}/{total_attempts} 次尝试）：HTTP {status}，{wait_sec:.1f}s 后重试...")
            time.sleep(wait_sec)
        except requests.exceptions.RequestException as exc:
            if attempt >= total_attempts:
                raise
            wait_sec = min(retry_delay * (2 ** (attempt - 1)), 15.0)
            print(f"  Gist 推送失败（第 {attempt}/{total_attempts} 次尝试）：{exc}，{wait_sec:.1f}s 后重试...")
            time.sleep(wait_sec)

    raise RuntimeError("Gist 推送失败")


def _publish_to_gist_and_report(
    yaml_text: str,
    gist_filename: str,
    env_gist_id: str,
    env_token: str,
    description: str,
    public: bool,
    extra_files: Optional[Dict[str, str]],
    retries: int,
    file_labels: Optional[Dict[str, str]] = None,
    step_label: str = "[5/5]",
    gh_proxy: Optional[str] = None,
) -> None:
    all_filenames = [gist_filename] + [k for k in (extra_files or {}).keys() if k != gist_filename]
    proxy_prefix = _normalize_gh_proxy(os.environ.get("GH_PROXY", "") if gh_proxy is None else gh_proxy)
    proxy_desc = f"，代理：{proxy_prefix}" if proxy_prefix else "，直连 api.github.com"
    print(f"{step_label} 正在推送到 GitHub Gist（共 {len(all_filenames)} 个文件：{', '.join(all_filenames)}{proxy_desc}）...")
    gist_info = push_to_gist(
        yaml_content=yaml_text,
        filename=gist_filename,
        gist_id=env_gist_id,
        token=env_token,
        description=description,
        public=public,
        extra_files=extra_files,
        retries=retries,
        gh_proxy=proxy_prefix,
    )
    print(f"Gist 发布成功：ID={gist_info['id']}")
    print(f"Gist 页面：{gist_info['html_url']}")
    raw_urls = gist_info.get("raw_urls") or {}
    labels = file_labels or {}
    for fname in all_filenames:
        raw_url = raw_urls.get(fname) or (gist_info.get("raw_url") if fname == gist_filename else None)
        if raw_url:
            label = labels.get(fname, fname)
            print(f"{label} Raw 链接：{raw_url}")
            if proxy_prefix:
                print(f"{label} 代理 Raw 链接：{proxy_prefix}/{raw_url}")
    if not env_gist_id and gist_info.get("id"):
        print(f"提示：建议将 GIST_ID={gist_info['id']} 写入环境变量，后续运行将直接覆盖更新同一 Gist。")


def merge_history_valid_results(
    valid_results: List[Dict[str, Any]],
    history_nodes: Dict[str, Any],
    now_ts: float,
    ttl_sec: float,
    default_latency_ms: int,
    max_fails: int = DEFAULT_HISTORY_MAX_FAILS,
    min_speed_kbps: float = 0.0,
) -> int:
    """将历史库中在 TTL 期限内曾通过筛选且连续失败次数未超限的节点合并进 valid_results（去重并跳过 CN 节点）。

    合并门槛不变（last_filtered_ok 在 TTL 内、fail_count<=max_fails）；合并节点的
    score 由上次实测分按连续失败/年龄衰减得到，仅用于排序展示，不作额外门槛。
    """
    valid_fps = {_proxy_fingerprint(item["node"]) for item in valid_results if isinstance(item.get("node"), dict)}
    merged_count = 0
    for fp, entry in history_nodes.items():
        if fp in valid_fps or not isinstance(entry, dict):
            continue
        node = entry.get("node")
        if not isinstance(node, dict) or not is_valid_proxy_node(node):
            continue
        last_fok = float(entry.get("last_filtered_ok") or 0.0)
        if last_fok <= 0:
            continue
        if max_fails >= 0 and int(entry.get("fail_count") or 0) > max_fails:
            continue
        if ttl_sec > 0 and (now_ts - last_fok) > ttl_sec:
            continue
        raw_name = re.sub(r"[\r\n]+", " ", str(node.get("name") or "")).strip() or "node"
        cc = str(entry.get("country_code") or "").strip().upper()
        if not cc or cc in ("UN", "XX"):
            cc = infer_country_code_from_name(raw_name)
        if is_cn_node(node, cc) or is_unknown_country_code(cc):
            continue
        _lat = int(entry.get("last_latency_ms") or default_latency_ms)
        _spd = float(entry.get("last_speed_kbps") or 0.0)
        _age_days = max(0.0, (now_ts - last_fok) / 86400.0) if last_fok > 0 else 0.0
        _ls = entry.get("last_score")
        _hscore = _history_score(
            _lat,
            _spd,
            int(entry.get("fail_count") or 0),
            _age_days,
            int(default_latency_ms or 1000),
            float(min_speed_kbps or 0.0),
            float(_ls) if _ls is not None else None,
        )
        valid_results.append(
            {
                "node": dict(node),
                "raw_name": raw_name,
                "latency_ms": _lat,
                "speed_kbps": _spd,
                "country_code": cc or "UN",
                "ip": "",
                "from_history": True,
                "score": _hscore,
                "score_pass": True,
                "score_parts": {},
            }
        )
        valid_fps.add(fp)
        merged_count += 1
    return merged_count


def main() -> None:
    parser = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "多订阅聚合、去重、真实延迟/下载测速、国家归类与 GitHub Gist 自动发布工具\n"
            "支持协议：vmess / vless(TLS/Reality) / trojan / ss(含SS2022) / hysteria2(hy2) / tuic / socks5 / http(s)\n"
            "（Clash YAML 订阅还支持 Mihomo 兼容的其他协议原样透传）"
        ),
        epilog=(
            "环境变量：\n"
            "  GITHUB_TOKEN    GitHub Personal Access Token（具备 gist 权限），配置后自动推送到 Gist\n"
            "  GIST_ID         目标 Gist ID；首次新建后建议写入环境变量以便后续覆盖更新\n\n"
            "常用示例：\n"
            "  1) 首次拉取多个订阅并测速生成 4 个配置（同时自动推送 Gist）：\n"
            "     python update_multi_sub_config.py --sub https://a.com/sub --sub https://b.com/sub --mihomo D:\\bin\\mihomo.exe\n\n"
            "  2) 放宽延迟/速度阈值并打印每个节点逐网址明细：\n"
            "     python update_multi_sub_config.py --max-latency 4000 --timeout 6 --min-speed 200 -v\n\n"
            "  3) 不传 --sub，直接刷新历史库中的全部订阅与节点：\n"
            "     python update_multi_sub_config.py --mihomo D:\\bin\\mihomo.exe\n\n"
            "  4) 跳过拉取与测速，直接把本地 4 个文件手动上传到 Gist：\n"
            "     python update_multi_sub_config.py --push-local --gist-retries 5\n\n"
            "  5) 查看或手动清理本地历史订阅链接：\n"
            "     python update_multi_sub_config.py --list-subs\n"
            "     python update_multi_sub_config.py --remove-sub 2 --remove-sub example.com --list-subs\n"
            "     python update_multi_sub_config.py --prune-failed-subs"
        ),
    )

    grp_basic = parser.add_argument_group("1. 订阅来源与基础设置")
    grp_basic.add_argument("--sub", action="append", default=[], help="订阅链接（支持 YAML / Base64 / 分享链接，可多次传入；使用 --push-local 或历史库已有订阅时可省略）")
    grp_basic.add_argument("--mihomo", default="mihomo", help="Mihomo 内核可执行文件路径（默认：mihomo，找不到时自动探测脚本同目录）")
    grp_basic.add_argument("--ua", default="ClashMeta", help="拉取订阅时使用的 User-Agent（默认：ClashMeta）")
    grp_basic.add_argument("--sub-retries", type=int, default=3, help="单个订阅拉取遇到网络抖动/5xx/限流时的最大重试次数（默认：3）")
    grp_basic.add_argument("--client-port", type=int, default=7890, help="输出 YAML 配置中的 mixed-port（默认：7890）")
    grp_basic.add_argument("--keep-temp", action="store_true", help="保留临时测速配置文件 .temp_mihomo_probe_<pid>.yaml（注：Mihomo 启动失败时默认自动保留）")
    grp_basic.add_argument("-v", "--verbose", action="store_true", help="实时显示每个节点（含 ✔ 通过与 ✘ 淘汰）在各测速网址的耗时/失败原因明细")

    grp_out = parser.add_argument_group("2. 输出文件设置（共 4 个文件）")
    grp_out.add_argument("--out", default="mihomo_filtered.yaml", help="输出过滤后可用节点 YAML 路径（默认：mihomo_filtered.yaml）")
    grp_out.add_argument("--v2rayn-out", default="v2rayn_filtered.txt", help="输出过滤后可用节点 v2rayN Base64 订阅路径；设为空字符串 \"\" 可禁用（默认：v2rayn_filtered.txt）")
    grp_out.add_argument("--raw-out", default="mihomo_all.yaml", help="输出过滤前历史全量节点 YAML 路径；设为空字符串 \"\" 可禁用（默认：mihomo_all.yaml）")
    grp_out.add_argument("--raw-v2rayn-out", default="v2rayn_all.txt", help="输出过滤前历史全量节点 v2rayN Base64 订阅路径；设为空字符串 \"\" 可禁用（默认：v2rayn_all.txt）")
    grp_out.add_argument("--country-out-dir", default="countries", help="按国家拆分输出 mihomo_filtered_<CC>.yaml 与 v2rayn_filtered_<CC>.txt 的目录；设为空字符串 \"\" 可禁用（默认：countries）")
    grp_out.add_argument("--max-nodes", type=int, default=1000, help="filtered 最多保留的节点数（按综合分数排名截取前 N 名，设 <= 0 不限制；默认：1000）；all 按分数保留前 max(200, filtered 实际写入数量) 个（--max-nodes<=0 时不限量）")

    grp_probe = parser.add_argument_group("3. 连通性、延迟与下载测速")
    grp_probe.add_argument("--workers", type=int, default=16, help="并发检测线程数，每线程独占独立本地端口（默认：16，建议 8~32）")
    grp_probe.add_argument("--score-threshold", type=float, default=DEFAULT_SCORE_THRESHOLD, help=f"打分通过阈值（0~100，默认：{DEFAULT_SCORE_THRESHOLD:g}）；probe 30%% + latency 30%% + speed 25%% + geo 15%%，任一分项<0.25 时总分上限收紧到阈值-1")
    grp_probe.add_argument("--max-latency", type=int, default=1000, help="延迟评分锚点，单位 ms：中位延迟等于此值时 latency 分项约 0.5（默认：1000）")
    grp_probe.add_argument("--timeout", type=float, default=3.0, help="单节点单次网址请求超时时间，单位秒（默认：3.0）")
    grp_probe.add_argument("--probe-url", action="append", default=[], help="自定义测速网址（可多次传入；默认探测 gstatic/cloudflare/googlevideo/apple/amazonaws/github 共 6 个地址）")
    grp_probe.add_argument("--min-probe-ok", type=int, default=DEFAULT_MIN_PROBE_OK, help=f"探测分满分锚点：成功探测数达到此值时 probe 分项达标部分计满（默认：{DEFAULT_MIN_PROBE_OK}）")
    grp_probe.add_argument("--required-probe-url", default=DEFAULT_REQUIRED_PROBE_URL, help=f"必过测速网址（若在测速列表中则必须通过且达标）；设为空字符串 \"\" 可关闭（默认：{DEFAULT_REQUIRED_PROBE_URL}）")
    grp_probe.add_argument("--geoip-url", action="append", default=[], help="多源国家 IP 检测接口（可多次传入，默认 Cloudflare + country.is + geojs + ipinfo + ip.sb + ifconfig.co + ipwho.is + ipleak + ipquery 共 9 个）")
    grp_probe.add_argument("--geoip-min-agree", type=int, default=DEFAULT_GEOIP_MIN_AGREE, help="多源国家检测满分锚点：top 源数量达到此值时 geo 分项一致性部分计满；<= 0 表示超过半数一致（默认：0，即 5/9）；不足锚点但无平局时只扣 geo 分，最低置信度仍需至少 3 源")
    grp_probe.add_argument("--min-speed", type=float, default=200.0, help="下载速度评分锚点，单位 KB/s：实测等于此值时 speed 分项 0.5；通过必过测速的节点都会测速，测速失败计 0 分；设为 0 可跳过下载测速并重新归一化权重（默认：200.0）")
    grp_probe.add_argument("--speed-url", default=DEFAULT_SPEED_URL, help=f"下载测速主 URL，失败或异常响应时自动回退到 proof.ovh.net / cdn.kernel.org（默认：{DEFAULT_SPEED_URL}）")
    grp_probe.add_argument("--speed-timeout", type=float, default=8.0, help="单节点下载测速总超时时间，单位秒（默认：8.0）")

    grp_hist = parser.add_argument_group("4. 本地历史库与手动清理订阅")
    grp_hist.add_argument("--history-file", default="sub_node_history.json", help="本地历史订阅与节点库 JSON 文件路径；设为空字符串 \"\" 可禁用历史功能（默认：sub_node_history.json）")
    grp_hist.add_argument("--history-ttl-days", type=float, default=3.0, help="历史订阅或节点连续不可连接超过多少天自动剔除；设 <= 0 不剔除（默认：3.0）")
    grp_hist.add_argument("--history-max-fails", type=int, default=DEFAULT_HISTORY_MAX_FAILS, help=f"历史节点合并进 filtered 允许的最大连续失败次数，超过即踢出；设 < 0 不限制（默认：{DEFAULT_HISTORY_MAX_FAILS}）")
    grp_hist.add_argument("--list-subs", action="store_true", help="列出本地历史库中保存的所有订阅链接、失败次数与最近成功时间后退出")
    grp_hist.add_argument("--remove-sub", action="append", default=[], help="从本地历史库删除指定订阅（支持序号、完整链接或关键字，可多次传入）后退出")
    grp_hist.add_argument("--prune-failed-subs", action="store_true", help="立即清理本地历史库中所有拉取失败（fail_count > 0）的订阅链接后退出")
    grp_hist.add_argument("--clear-subs", action="store_true", help="清空本地历史库中的全部订阅链接（保留节点库）后退出")

    grp_gist = parser.add_argument_group("5. GitHub Gist 自动发布与手动上传")
    grp_gist.add_argument("--push-local", action="store_true", help="跳过拉取订阅与测速，直接上传本地配置文件（--out、--v2rayn-out、--raw-out、--raw-v2rayn-out）到 GitHub Gist")
    grp_gist.add_argument("--gist-id", default="", help="目标 GitHub Gist ID，留空则读取环境变量 GIST_ID；均为空则新建 Gist")
    grp_gist.add_argument("--gist-file", default="", help="Gist 中过滤后 YAML 文件名（默认与 --out 文件名一致）")
    grp_gist.add_argument("--gist-v2rayn-file", default="", help="Gist 中过滤后 v2rayN 订阅文件名（默认与 --v2rayn-out 文件名一致）")
    grp_gist.add_argument("--gist-raw-file", default="", help="Gist 中过滤前全量 YAML 文件名（默认与 --raw-out 文件名一致）")
    grp_gist.add_argument("--gist-raw-v2rayn-file", default="", help="Gist 中过滤前全量 v2rayN 订阅文件名（默认与 --raw-v2rayn-out 文件名一致）")
    grp_gist.add_argument("--gist-public", action="store_true", help="首次新建 Gist 时设为公开（默认创建私有 Secret Gist）")
    grp_gist.add_argument("--gist-retries", type=int, default=3, help="推送 Gist 遇到网络错误/限流/5xx 时的最大重试次数（默认：3）")
    grp_gist.add_argument("--gh-proxy", default=os.environ.get("GH_PROXY", "https://gh-proxy.com"), help="GitHub Gist 推送代理前缀；设为空字符串 \"\" 可直连 api.github.com（默认：https://gh-proxy.com，亦支持 GH_PROXY 环境变量）")
    grp_gist.add_argument("--no-gist-countries", action="store_true", help="推送 Gist 时不附带 --country-out-dir 中按国家拆分的配置文件")
    args = parser.parse_args()

    if args.list_subs or args.remove_sub or args.prune_failed_subs or args.clear_subs:
        manage_subscription_history(
            history_path=args.history_file.strip(),
            list_subs=args.list_subs,
            remove_targets=args.remove_sub,
            prune_failed=args.prune_failed_subs,
            clear_all=args.clear_subs,
        )
        return

    if args.push_local:
        out_abs = os.path.abspath(args.out)
        if not os.path.isfile(out_abs):
            raise FileNotFoundError(f"本地 YAML 配置文件不存在：{out_abs}")
        with open(out_abs, "r", encoding="utf-8") as f:
            yaml_text = f.read()
        if not yaml_text.strip():
            raise ValueError(f"本地 YAML 配置文件为空：{out_abs}")

        gist_filename = args.gist_file.strip() or os.path.basename(out_abs) or "profile.yaml"
        extra_files: Dict[str, str] = {}
        file_labels: Dict[str, str] = {gist_filename: "YAML 订阅（过滤后）"}

        optional_local_files = [
            (args.v2rayn_out.strip(), args.gist_v2rayn_file.strip(), "v2rayn_filtered.txt", "Base64 订阅（过滤后 v2rayN）", True),
            (args.raw_out.strip(), args.gist_raw_file.strip(), "mihomo_all.yaml", "YAML 订阅（过滤前全量）", False),
            (args.raw_v2rayn_out.strip(), args.gist_raw_v2rayn_file.strip(), "v2rayn_all.txt", "Base64 订阅（过滤前全量 v2rayN）", True),
        ]
        for local_path, gist_name_override, fallback_name, label, do_strip in optional_local_files:
            if not local_path:
                continue
            abs_p = os.path.abspath(local_path)
            if os.path.isfile(abs_p):
                with open(abs_p, "r", encoding="utf-8") as f:
                    content = f.read()
                if do_strip:
                    content = content.strip()
                if content.strip():
                    fname = gist_name_override or os.path.basename(abs_p) or fallback_name
                    extra_files[fname] = content
                    file_labels[fname] = label
            else:
                print(f"提示：未找到本地文件（{abs_p}），跳过上传 {label}。")

        if not args.no_gist_countries and args.country_out_dir.strip():
            for fname, (_cc, content, c_label) in _collect_country_files_from_dir(args.country_out_dir.strip()).items():
                extra_files[fname] = content
                file_labels[fname] = c_label

        env_token = os.environ.get("GITHUB_TOKEN", "").strip()
        if not env_token:
            raise ValueError("手动上传 Gist 缺少 GITHUB_TOKEN 环境变量")
        env_gist_id = (args.gist_id or os.environ.get("GIST_ID", "")).strip()
        _publish_to_gist_and_report(
            yaml_text=yaml_text,
            gist_filename=gist_filename,
            env_gist_id=env_gist_id,
            env_token=env_token,
            description="Manual upload Mihomo profile",
            public=args.gist_public,
            extra_files=extra_files or None,
            retries=args.gist_retries,
            file_labels=file_labels,
            step_label="[手动上传]",
            gh_proxy=args.gh_proxy.strip(),
        )
        return

    history_path = args.history_file.strip()
    use_history = bool(history_path)
    ttl_sec = max(0.0, float(args.history_ttl_days)) * 86400.0
    now_ts = time.time()

    history: Dict[str, Any] = load_history(history_path) if use_history else {"version": 1, "subscriptions": {}, "nodes": {}}
    cli_subs = [u.strip() for u in args.sub if u.strip()]

    if use_history:
        for u in cli_subs:
            if u not in history["subscriptions"]:
                history["subscriptions"][u] = {
                    "first_seen": now_ts,
                    "last_ok": 0.0,
                    "last_attempt": 0.0,
                    "fail_count": 0,
                }
        effective_subs = list(history["subscriptions"].keys())
    else:
        effective_subs = cli_subs

    if not effective_subs:
        parser.error("未使用 --push-local 且历史库中无订阅链接时，必须至少传入一个 --sub 订阅链接。")

    sub_headers = {"User-Agent": args.ua}
    sub_workers = max(1, min(args.workers, len(effective_subs)))
    print(
        f"[1/5] 正在并发拉取并解析 {len(effective_subs)} 个订阅（并发数 {sub_workers}"
        + (f"，含历史订阅，本次新增 {len(cli_subs)} 个" if use_history else "")
        + "）..."
    )
    sub_status: Dict[str, tuple] = {}
    fetched_proxies = fetch_and_parse_proxies(
        effective_subs,
        sub_headers,
        sub_status_out=sub_status,
        max_workers=args.workers,
        retries=args.sub_retries,
    )
    cn_fetched = [p for p in fetched_proxies if is_cn_node(p)]
    if cn_fetched:
        fetched_proxies = [p for p in fetched_proxies if not is_cn_node(p)]
        print(f"已过滤 {len(cn_fetched)} 个中国节点。")

    pruned_subs = 0
    if use_history:
        fetch_done_ts = time.time()
        for u, (ok, _cnt, _err) in sub_status.items():
            entry = history["subscriptions"].setdefault(
                u,
                {"first_seen": fetch_done_ts, "last_ok": 0.0, "last_attempt": 0.0, "fail_count": 0},
            )
            entry["last_attempt"] = fetch_done_ts
            if ok:
                entry["last_ok"] = fetch_done_ts
                entry["fail_count"] = 0
            else:
                entry["fail_count"] = int(entry.get("fail_count") or 0) + 1
        pruned_subs = prune_history_section(history["subscriptions"], fetch_done_ts, ttl_sec)

        new_nodes_added = 0
        for p in fetched_proxies:
            fp = _proxy_fingerprint(p)
            if fp not in history["nodes"]:
                history["nodes"][fp] = {
                    "node": dict(p),
                    "first_seen": fetch_done_ts,
                    "last_ok": 0.0,
                    "last_attempt": 0.0,
                    "fail_count": 0,
                }
                new_nodes_added += 1
            else:
                history["nodes"][fp]["node"] = dict(p)

        invalid_hist_fps = [
            fp for fp, entry in history["nodes"].items()
            if not (isinstance(entry, dict) and isinstance(entry.get("node"), dict) and is_valid_proxy_node(entry["node"]))
        ]
        for fp in invalid_hist_fps:
            history["nodes"].pop(fp, None)
        if invalid_hist_fps:
            print(f"已从历史库清理 {len(invalid_hist_fps)} 个畸形/无效节点。")

        cn_hist_fps = [
            fp for fp, entry in history["nodes"].items()
            if isinstance(entry, dict) and isinstance(entry.get("node"), dict) and is_cn_node(entry["node"], str(entry.get("country_code") or ""))
        ]
        for fp in cn_hist_fps:
            history["nodes"].pop(fp, None)
        if cn_hist_fps:
            print(f"已从历史库剔除 {len(cn_hist_fps)} 个中国节点。")

        save_history(history_path, history)
        all_hist_raw_nodes = [
            entry["node"]
            for entry in history["nodes"].values()
            if isinstance(entry, dict) and isinstance(entry.get("node"), dict)
        ]
        proxies, _, name_to_fp = _dedup_and_rename_proxies(all_hist_raw_nodes)
        print(
            f"历史库合并完成：本次拉取 {len(fetched_proxies)} 个节点（新增 {new_nodes_added} 个），"
            f"当前待测历史节点共 {len(proxies)} 个"
            + (f"，已剔除 {pruned_subs} 个超期失效订阅" if pruned_subs else "")
            + "。"
        )
    else:
        proxies, _, name_to_fp = _dedup_and_rename_proxies(fetched_proxies)
        print(f"共解析出 {len(proxies)} 个节点。")

    if not proxies:
        raise RuntimeError("未解析出任何有效节点，请检查订阅链接或格式。")

    worker_count = max(1, min(args.workers, len(proxies)))
    ports = find_free_ports(worker_count + 1)
    api_port = ports[0]
    worker_ports = ports[1:]
    proxy_names = [p["name"] for p in proxies]

    listeners = []
    probe_groups = []
    slot_sessions: List[requests.Session] = []
    slot_queue: "queue.Queue[tuple[int, str, requests.Session]]" = queue.Queue()
    for idx, w_port in enumerate(worker_ports):
        g_name = f"PROBE_POOL_{idx}"
        listeners.append(
            {
                "name": f"probe-{idx}",
                "type": "mixed",
                "port": w_port,
                "listen": "127.0.0.1",
                "proxy": g_name,
            }
        )
        probe_groups.append(
            {
                "name": g_name,
                "type": "select",
                "include-all-proxies": True,
            }
        )
        api_sess = requests.Session()
        api_sess.trust_env = False
        slot_sessions.append(api_sess)
        slot_queue.put((w_port, g_name, api_sess))

    temp_cfg_path = f".temp_mihomo_probe_{os.getpid()}.yaml"
    api_base = f"http://127.0.0.1:{api_port}"
    api_headers = {"Content-Type": "application/json"}

    temp_cfg = {
        "mode": "rule",
        "log-level": "silent",
        "external-controller": f"127.0.0.1:{api_port}",
        "listeners": listeners,
        "proxies": proxies,
        "proxy-groups": probe_groups,
        "rules": ["MATCH,REJECT"],
    }

    with open(temp_cfg_path, "w", encoding="utf-8") as f:
        dump_yaml_no_alias(temp_cfg, f)

    mihomo_bin = _resolve_mihomo_path(args.mihomo)
    quarantined_count = 0
    for _ in range(100):
        try:
            chk = subprocess.run(
                [mihomo_bin, "-t", "-f", temp_cfg_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
        except Exception:
            break
        if chk.returncode == 0:
            break
        diag_text = (chk.stdout or "") + "\n" + (chk.stderr or "")
        m_err = re.search(r"\bproxy\s+(\d+):", diag_text)
        if not m_err:
            break
        bad_idx = int(m_err.group(1))
        if not (0 <= bad_idx < len(proxies)):
            break
        bad_node = proxies.pop(bad_idx)
        bad_name = str(bad_node.get("name") or "")
        bad_fp = name_to_fp.pop(bad_name, None)
        if use_history and bad_fp:
            history["nodes"].pop(bad_fp, None)
        quarantined_count += 1
        print(f"  ⚠ 自动剔除 Mihomo 无法解析的节点 #{bad_idx}：{bad_name}")
        if not proxies:
            break
        temp_cfg["proxies"] = proxies
        with open(temp_cfg_path, "w", encoding="utf-8") as f:
            dump_yaml_no_alias(temp_cfg, f)

    if quarantined_count and use_history:
        save_history(history_path, history)
    if not proxies:
        raise RuntimeError("剔除异常节点后已无剩余可测节点。")

    print(f"[2/5] 启动临时 Mihomo 内核（{worker_count} 个独立并发通道，API 端口 {api_port}）...")
    proc = subprocess.Popen(
        [mihomo_bin, "-f", temp_cfg_path],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    valid_results: List[Dict[str, Any]] = []
    detected_country_by_fp: Dict[str, str] = {}
    stop_event = threading.Event()
    interrupted = False
    keep_temp = bool(args.keep_temp)
    executor: Optional[ThreadPoolExecutor] = None
    try:
        if not wait_for_controller(api_base, api_headers, timeout=10.0, proc=proc):
            keep_temp = True
            try:
                diag = subprocess.run(
                    [mihomo_bin, "-t", "-f", temp_cfg_path],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )
                diag_out = (diag.stdout or "") + ("\n" + diag.stderr if diag.stderr else "")
                if diag_out.strip():
                    print("Mihomo 启动诊断输出：")
                    print(diag_out.strip())
            except Exception:
                pass
            raise RuntimeError(f"临时 Mihomo 内核启动失败，已保留临时配置文件供排查：{os.path.abspath(temp_cfg_path)}")

        probe_urls = [u.strip() for u in args.probe_url if u.strip()] or DEFAULT_PROBE_URLS
        geoip_urls = [u.strip() for u in args.geoip_url if u.strip()] or DEFAULT_GEOIP_URLS
        effective_geo_agree = (len(geoip_urls) // 2 + 1) if args.geoip_min_agree <= 0 else max(1, min(args.geoip_min_agree, len(geoip_urls)))
        geo_floor = min(3, max(1, len(geoip_urls)))
        req_url = (args.required_probe_url or "").strip()
        req_desc = f"，必过：{req_url}" if req_url and req_url in probe_urls else ""
        speed_desc = f"，下载测速锚点 {args.min_speed:g} KB/s" if args.min_speed > 0 else "，跳过下载测速"
        print(
            f"[3/5] 并发检测 {len(proxies)} 个节点（打分制 >= {args.score_threshold:g} 分{req_desc}，单次超时 {args.timeout:g}s"
            f"{speed_desc}，延迟锚点 {args.max_latency}ms，国家最低 {geo_floor} 源无平局（满分锚点 {effective_geo_agree}/{len(geoip_urls)}），必过点失败/国家不确定直接淘汰，测速目标：{', '.join(probe_urls)}）..."
        )
        probe_stats: Dict[str, Any] = {
            "urls": {u: {"ok": 0, "fail": 0, "reasons": {}} for u in probe_urls},
            "api_switch_failed": 0,
            "required_url_failed": 0,
            "speed_failed": 0,
            "speed_too_slow": 0,
            "speed_too_slow_kbps": [],
            "cn_excluded": 0,
            "unknown_country_excluded": 0,
            "country_mismatch": 0,
            "country_insufficient": 0,
            "score_buckets": {"<40": 0, "40-49": 0, "50-59": 0, "60+": 0},
        }
        stats_lock = threading.Lock()

        def _probe_with_slot(target_node: Dict[str, Any]) -> tuple:
            detail: Dict[str, Any] = {}
            node_name = str(target_node.get("name") or "")
            if stop_event.is_set():
                return None, node_name, detail
            slot_port, slot_group, slot_api_sess = slot_queue.get()
            try:
                if stop_event.is_set():
                    return None, node_name, detail
                res = probe_single_node(
                    target_node,
                    slot_group,
                    api_base,
                    api_headers,
                    slot_port,
                    args.max_latency,
                    args.timeout,
                    probe_urls,
                    args.min_speed,
                    args.speed_url,
                    args.speed_timeout,
                    probe_stats,
                    stats_lock,
                    stop_event,
                    detail,
                    slot_api_sess,
                    geoip_urls=geoip_urls,
                    geoip_min_agree=args.geoip_min_agree,
                    min_probe_ok=args.min_probe_ok,
                    required_probe_url=args.required_probe_url,
                    score_threshold=args.score_threshold,
                )
                return res, node_name, detail
            finally:
                slot_queue.put((slot_port, slot_group, slot_api_sess))

        total_nodes = len(proxies)
        done_count = 0
        probe_start = time.perf_counter()
        last_draw = 0.0

        def _format_sec(sec: float) -> str:
            s = max(0, int(sec))
            m, s = divmod(s, 60)
            h, m = divmod(m, 60)
            return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

        def _draw_progress(force: bool = False) -> None:
            nonlocal last_draw
            now = time.perf_counter()
            if not force and (now - last_draw) < 0.1 and done_count < total_nodes:
                return
            last_draw = now
            pct = (done_count / total_nodes) * 100.0 if total_nodes else 100.0
            bar_w = 24
            filled = int(bar_w * done_count / total_nodes) if total_nodes else bar_w
            bar = "█" * filled + "░" * (bar_w - filled)
            elapsed = now - probe_start
            eta = (elapsed / done_count) * (total_nodes - done_count) if done_count > 0 else 0.0
            line = (
                f"\r[进度] [{bar}] {done_count}/{total_nodes} ({pct:5.1f}%) "
                f"| 可用: {len(valid_results)} | 用时: {_format_sec(elapsed)} | 预计剩余: {_format_sec(eta)}"
            )
            sys.stdout.write(line)
            sys.stdout.flush()

        _draw_progress(force=True)
        executor = ThreadPoolExecutor(max_workers=worker_count)
        pending = {executor.submit(_probe_with_slot, node) for node in proxies}
        while pending:
            done_futs, pending = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
            if not done_futs:
                _draw_progress(force=False)
                continue
            for fut in done_futs:
                res, node_name, detail = fut.result()
                done_count += 1
                fp = name_to_fp.get(node_name)
                detected_cc = ""
                if res and res.get("country_code") and res["country_code"] not in ("UN", "XX"):
                    detected_cc = str(res["country_code"]).upper()
                elif detail.get("country_code") and detail["country_code"] not in ("UN", "XX"):
                    detected_cc = str(detail["country_code"]).upper()
                if detected_cc == "CN":
                    if use_history and fp and not stop_event.is_set():
                        history["nodes"].pop(fp, None)
                    if res is not None:
                        probe_stats["cn_excluded"] += 1
                        res = None
                        detail["reason"] = "中国节点已剔除"
                elif res is not None:
                    final_cc = str(res.get("country_code") or "").strip().upper()
                    if is_unknown_country_code(final_cc):
                        final_cc = infer_country_code_from_name(str(res.get("raw_name") or node_name))
                    if is_unknown_country_code(final_cc):
                        probe_stats["unknown_country_excluded"] += 1
                        res = None
                        detail["reason"] = "无法识别国家已剔除"
                    else:
                        res["country_code"] = final_cc
                        if fp:
                            detected_country_by_fp[fp] = final_cc
                elif fp and detected_cc:
                    detected_country_by_fp[fp] = detected_cc
                score_pass = bool(res is not None and res.get("score_pass"))
                if res is not None and not stop_event.is_set():
                    _sv = float(res.get("score") or 0.0)
                    _bk = "<40" if _sv < 40 else ("40-49" if _sv < 50 else ("50-59" if _sv < 60 else "60+"))
                    probe_stats.setdefault("score_buckets", {})[_bk] = probe_stats["score_buckets"].get(_bk, 0) + 1
                if use_history and not stop_event.is_set():
                    if fp and fp in history["nodes"]:
                        n_entry = history["nodes"][fp]
                        ts_now = time.time()
                        n_entry["last_attempt"] = ts_now
                        if detected_cc:
                            n_entry["country_code"] = detected_cc
                        if score_pass:
                            n_entry["last_ok"] = ts_now
                            n_entry["last_filtered_ok"] = ts_now
                            n_entry["fail_count"] = 0
                            n_entry["last_latency_ms"] = int(res["latency_ms"])
                            n_entry["last_speed_kbps"] = float(res.get("speed_kbps") or 0.0)
                            n_entry["last_score"] = float(res.get("score") or 0.0)
                            n_entry["last_probe_ok"] = int(res.get("probe_ok_count") or 0)
                            n_entry["last_geo_agree"] = int(res.get("geo_agree_count") or 0)
                        else:
                            if detail.get("reachable"):
                                n_entry["last_ok"] = ts_now
                                if res is not None:
                                    n_entry["last_score"] = float(res.get("score") or 0.0)
                                    n_entry["last_latency_ms"] = int(res["latency_ms"])
                                    n_entry["last_speed_kbps"] = float(res.get("speed_kbps") or 0.0)
                                    n_entry["last_probe_ok"] = int(res.get("probe_ok_count") or 0)
                                    n_entry["last_geo_agree"] = int(res.get("geo_agree_count") or 0)
                            n_entry["fail_count"] = int(n_entry.get("fail_count") or 0) + 1
                if score_pass:
                    valid_results.append(res)
                    spd_str = f" {res['speed_kbps']:6.1f}KB/s |" if res.get("speed_kbps") else ""
                    detail_str = ""
                    if args.verbose:
                        url_res = detail.get("url_results") if detail else None
                        if url_res:
                            parts = [f"{h}:{v}" for h, v in url_res]
                            detail_str = f" [{' | '.join(parts)}]"
                        elif res.get("url_latencies"):
                            parts = [
                                f"{urllib.parse.urlparse(u).netloc}:{ms}ms"
                                for u, ms in res["url_latencies"].items()
                            ]
                            detail_str = f" [{' | '.join(parts)}]"
                    sys.stdout.write("\r\033[K")
                    print(
                        f"  ✔ [{res['country_code']}] S{float(res.get('score') or 0):.0f} {res['latency_ms']:4d}ms |{spd_str} {res['raw_name']} ({res['ip']}){detail_str}"
                    )
                    _draw_progress(force=True)
                elif res is not None and args.verbose and not stop_event.is_set():
                    parts = [f"{h}:{v}" for h, v in detail.get("url_results", [])]
                    detail_str = f" [{' | '.join(parts)}]" if parts else ""
                    reason = detail.get("reason") or "分数未达线"
                    sys.stdout.write("\r\033[K")
                    print(f"  ✘ {node_name} | {reason}{detail_str}")
                    _draw_progress(force=True)
                elif args.verbose and detail and not stop_event.is_set():
                    parts = [f"{h}:{v}" for h, v in detail.get("url_results", [])]
                    detail_str = f" [{' | '.join(parts)}]" if parts else ""
                    reason = detail.get("reason") or "检测失败"
                    sys.stdout.write("\r\033[K")
                    print(f"  ✘ {node_name} | {reason}{detail_str}")
                    _draw_progress(force=True)
                else:
                    _draw_progress(force=(done_count == total_nodes))
        sys.stdout.write("\n")
        sys.stdout.flush()

        print(f"\n[检测统计] 总计 {total_nodes} 个节点 | 打分通过 {len(valid_results)} 个（阈值 {args.score_threshold:g}）：")
        for u in probe_urls:
            st = probe_stats["urls"].get(u, {"ok": 0, "fail": 0, "reasons": {}})
            reason_str = ", ".join(f"{k}:{v}" for k, v in st["reasons"].items())
            reason_part = f" ({reason_str})" if reason_str else ""
            print(f"  - {u} -> 成功 {st['ok']} | 失败 {st['fail']}{reason_part}")
        _buckets = probe_stats.get("score_buckets", {})
        if _buckets:
            print(
                f"  - 分数分布（通过打分候选）：<40:{_buckets.get('<40', 0)} | "
                f"40-49:{_buckets.get('40-49', 0)} | 50-59:{_buckets.get('50-59', 0)} | 60+:{_buckets.get('60+', 0)}"
            )
        if (
            probe_stats["required_url_failed"]
            or probe_stats["speed_failed"]
            or probe_stats["speed_too_slow"]
            or probe_stats["api_switch_failed"]
            or probe_stats["cn_excluded"]
            or probe_stats["unknown_country_excluded"]
            or probe_stats["country_mismatch"]
            or probe_stats["country_insufficient"]
        ):
            spd_list = probe_stats.get("speed_too_slow_kbps", [])
            spd_range = (
                f"（锚点 {args.min_speed:g}KB/s，低于锚点实测 {min(spd_list):g}~{max(spd_list):g}KB/s）"
                if spd_list
                else ""
            )
            print(
                f"  - 硬门槛淘汰：必过点失败 {probe_stats['required_url_failed']} | "
                f"下载测速失败(计0分) {probe_stats['speed_failed']} | "
                f"速度低于锚点 {probe_stats['speed_too_slow']}{spd_range} | "
                f"内核切换失败 {probe_stats['api_switch_failed']} | "
                f"中国节点剔除 {probe_stats['cn_excluded']} | "
                f"国家未知剔除 {probe_stats['unknown_country_excluded']} | "
                f"国家平局/不一致 {probe_stats['country_mismatch']} | "
                f"国家源不足 {probe_stats['country_insufficient']}"
            )
    except KeyboardInterrupt:
        interrupted = True
        stop_event.set()
        sys.stdout.write("\n")
        print("收到 Ctrl+C，正在立即中止测速并清理临时 Mihomo 进程...")
        sys.stdout.flush()
    finally:
        stop_event.set()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)
        for api_sess in slot_sessions:
            try:
                api_sess.close()
            except Exception:
                pass
        if os.path.exists(temp_cfg_path):
            if keep_temp:
                print(f"已保留临时 Mihomo 配置文件：{os.path.abspath(temp_cfg_path)}")
            else:
                try:
                    os.remove(temp_cfg_path)
                except OSError:
                    pass

    if interrupted:
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(130)

    all_country_map: Dict[str, str] = {}
    if use_history:
        prune_ts = time.time()
        pruned_nodes = prune_history_section(history["nodes"], prune_ts, ttl_sec)
        hist_abs = save_history(history_path, history)
        surviving_raw_nodes = [
            entry["node"]
            for entry in history["nodes"].values()
            if isinstance(entry, dict) and isinstance(entry.get("node"), dict)
        ]
        all_output_proxies, _, all_name_to_fp = _dedup_and_rename_proxies(surviving_raw_nodes)
        for n_name, fp in all_name_to_fp.items():
            cc = detected_country_by_fp.get(fp) or str(history["nodes"].get(fp, {}).get("country_code") or "")
            if cc:
                all_country_map[n_name] = cc
        print(
            f"[历史库] 已保存 {hist_abs}：订阅保留 {len(history['subscriptions'])} 个（剔除 {pruned_subs} 个超期），"
            f"节点保留 {len(all_output_proxies)} 个（剔除 {pruned_nodes} 个超期）。"
        )
    else:
        all_output_proxies = proxies
        for n_name, fp in name_to_fp.items():
            if fp in detected_country_by_fp:
                all_country_map[n_name] = detected_country_by_fp[fp]

    current_valid_by_fp: Dict[str, Dict[str, Any]] = {
        _proxy_fingerprint(item["node"]): item
        for item in valid_results
        if isinstance(item.get("node"), dict)
    }

    def _all_rank_key(n_name: str, fp: Optional[str]) -> tuple:
        if fp and fp in current_valid_by_fp:
            it = current_valid_by_fp[fp]
            return (0, _node_score_sort_key(it), 0.0)
        entry = history["nodes"].get(fp, {}) if (use_history and fp) else {}
        if isinstance(entry, dict):
            last_fok = float(entry.get("last_filtered_ok") or 0.0)
            if last_fok > 0:
                lat = int(entry.get("last_latency_ms") or args.max_latency)
                spd = float(entry.get("last_speed_kbps") or 0.0)
                _ls = entry.get("last_score")
                _hs = _history_score(
                    lat,
                    spd,
                    int(entry.get("fail_count") or 0),
                    max(0.0, (time.time() - last_fok) / 86400.0),
                    int(args.max_latency or 1000),
                    float(args.min_speed or 0.0),
                    float(_ls) if _ls is not None else None,
                )
                hist_item = {"score": _hs, "latency_ms": lat, "speed_kbps": spd, "from_history": True, "raw_name": n_name}
                return (1, _node_score_sort_key(hist_item), -last_fok)
            last_ok = float(entry.get("last_ok") or 0.0)
            fail_cnt = int(entry.get("fail_count") or 0)
            if last_ok > 0:
                return (2, (fail_cnt, -last_ok), 0.0)
            first_seen = float(entry.get("first_seen") or 0.0)
            return (3, (fail_cnt, -first_seen), 0.0)
        return (3, (0, 0.0), 0.0)

    def _resolved_all_cc(p: Dict[str, Any]) -> str:
        cc = (all_country_map.get(p["name"]) or "").strip().upper()
        if not cc or cc in ("UN", "XX"):
            cc = infer_country_code_from_name(p["name"])
        return cc

    all_output_proxies = [
        p for p in all_output_proxies
        if (cc := _resolved_all_cc(p)) != "CN" and not is_unknown_country_code(cc)
    ]
    # 先合并历史合格节点并生成 filtered，以其实际写入数量确定 all 的保留规模：
    # all 上限 = max(200, filtered 实际数量)（--max-nodes<=0 表示不限量）
    current_valid_count = len(valid_results)
    hist_merged_count = 0
    if use_history:
        hist_merged_count = merge_history_valid_results(
            valid_results=valid_results,
            history_nodes=history["nodes"],
            now_ts=time.time(),
            ttl_sec=ttl_sec,
            default_latency_ms=args.max_latency,
            max_fails=args.history_max_fails,
            min_speed_kbps=args.min_speed,
        )

    if not valid_results:
        raise RuntimeError("没有任何节点通过打分与国家检测，请降低 --score-threshold / --min-speed 或检查网络。")

    final_cfg = build_final_config(
        valid_results=valid_results,
        max_latency_ms=args.max_latency,
        client_mixed_port=args.client_port,
        max_nodes=args.max_nodes,
    )
    final_written_count = len(final_cfg["proxies"])

    all_cap = 0 if args.max_nodes <= 0 else max(DEFAULT_ALL_MIN_NODES, final_written_count)
    all_total_before_cap = len(all_output_proxies)
    if all_output_proxies:
        fps_map = all_name_to_fp if use_history else name_to_fp
        all_output_proxies.sort(key=lambda p: _all_rank_key(p["name"], fps_map.get(p["name"])))
        if all_cap > 0:
            all_output_proxies = all_output_proxies[:all_cap]

    raw_yaml_text = ""
    raw_gist_filename = ""
    raw_v2rayn_b64 = ""
    raw_v2rayn_filename = ""
    if (args.raw_out.strip() or args.raw_v2rayn_out.strip()) and all_output_proxies:
        raw_cfg = build_unfiltered_config(
            proxies=all_output_proxies,
            max_latency_ms=args.max_latency,
            client_mixed_port=args.client_port,
            country_map=all_country_map,
            max_nodes=all_cap,
        )
        raw_written_count = len(raw_cfg["proxies"])
        cap_note = f" / 原 {all_total_before_cap} 个" if all_total_before_cap > raw_written_count else ""
        if args.raw_out.strip():
            raw_yaml_text = dump_yaml_no_alias(raw_cfg)
            raw_out_abs = _atomic_write_text(args.raw_out.strip(), raw_yaml_text)
            raw_gist_filename = args.gist_raw_file.strip() or os.path.basename(raw_out_abs) or "mihomo_all.yaml"
            print(f"已写入过滤前全量 YAML 文件：{raw_out_abs}（保留 {raw_written_count} 个节点{cap_note}）")

        if args.raw_v2rayn_out.strip():
            raw_v2rayn_b64 = build_v2rayn_subscription(raw_cfg["proxies"])
            if raw_v2rayn_b64:
                raw_v2rayn_abs = _atomic_write_text(args.raw_v2rayn_out.strip(), raw_v2rayn_b64)
                raw_v2rayn_filename = args.gist_raw_v2rayn_file.strip() or os.path.basename(raw_v2rayn_abs) or "v2rayn_all.txt"
                print(f"已写入过滤前全量 v2rayN Base64 订阅：{raw_v2rayn_abs}（保留 {raw_written_count} 个节点{cap_note}）")

    cap_filtered_note = f"（按排名截断前 {args.max_nodes} 名）" if len(valid_results) > final_written_count else ""
    if hist_merged_count > 0:
        print(
            f"[4/5] 生成最终配置（本次实测通过 {current_valid_count} 个，"
            f"合并历史 {args.history_ttl_days:g} 天内曾通过 {hist_merged_count} 个，"
            f"最终保留 {final_written_count} 个可用节点{cap_filtered_note}）..."
        )
    else:
        print(f"[4/5] 生成最终配置（保留 {final_written_count}/{len(proxies)} 个可用节点{cap_filtered_note}）...")
    yaml_text = dump_yaml_no_alias(final_cfg)

    out_abs = _atomic_write_text(args.out, yaml_text)
    print(f"已写入本地 YAML 文件：{out_abs}")

    v2rayn_b64 = ""
    v2rayn_filename = ""
    if args.v2rayn_out.strip():
        v2rayn_b64 = build_v2rayn_subscription(final_cfg["proxies"])
        v2rayn_abs = _atomic_write_text(args.v2rayn_out.strip(), v2rayn_b64)
        v2rayn_filename = args.gist_v2rayn_file.strip() or os.path.basename(v2rayn_abs) or "v2rayn_filtered.txt"
        print(f"已写入本地 v2rayN Base64 订阅：{v2rayn_abs}")

    country_written: List[tuple] = []
    if args.country_out_dir.strip():
        country_cfgs = build_country_configs(
            final_cfg=final_cfg,
            max_latency_ms=args.max_latency,
            client_mixed_port=args.client_port,
        )
        country_written = write_country_configs(args.country_out_dir.strip(), country_cfgs)
        print(f"已按国家拆分写入 {len(country_written)} 个配置文件（{len(country_cfgs)} 个国家，含 YAML 与 v2rayN）至：{os.path.abspath(args.country_out_dir.strip())}")

    env_token = os.environ.get("GITHUB_TOKEN", "").strip()
    env_gist_id = (args.gist_id or os.environ.get("GIST_ID", "")).strip()
    if env_token:
        gist_filename = args.gist_file.strip() or os.path.basename(out_abs) or "profile.yaml"
        extra_files: Dict[str, str] = {}
        file_labels: Dict[str, str] = {gist_filename: "YAML 订阅（过滤后）"}
        if v2rayn_filename and v2rayn_b64:
            extra_files[v2rayn_filename] = v2rayn_b64
            file_labels[v2rayn_filename] = "Base64 订阅（过滤后 v2rayN）"
        if raw_gist_filename and raw_yaml_text:
            extra_files[raw_gist_filename] = raw_yaml_text
            file_labels[raw_gist_filename] = "YAML 订阅（过滤前全量）"
        if raw_v2rayn_filename and raw_v2rayn_b64:
            extra_files[raw_v2rayn_filename] = raw_v2rayn_b64
            file_labels[raw_v2rayn_filename] = "Base64 订阅（过滤前全量 v2rayN）"
        if not args.no_gist_countries and country_written:
            for _cc, fname, _fpath, content_str, c_label in country_written:
                extra_files[fname] = content_str
                file_labels[fname] = c_label
        _publish_to_gist_and_report(
            yaml_text=yaml_text,
            gist_filename=gist_filename,
            env_gist_id=env_gist_id,
            env_token=env_token,
            description=f"Auto-updated Mihomo profile ({len(valid_results)}/{len(proxies)} valid nodes)",
            public=args.gist_public,
            extra_files=extra_files or None,
            retries=args.gist_retries,
            file_labels=file_labels,
            step_label="[5/5]",
            gh_proxy=args.gh_proxy.strip(),
        )
    else:
        print("[5/5] 未检测到 GITHUB_TOKEN 环境变量，跳过 Gist 发布。")


if __name__ == "__main__":
    main()