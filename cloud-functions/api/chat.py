import json
import os
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler


def encode_json(data):
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


GENOME_RESOURCES = (
    ("菠萝", "Ananas comosus", ("菠萝", "pineapple", "ananas comosus")),
    ("百香果", "Passiflora edulis", ("百香果", "passion fruit", "passionfruit", "passiflora edulis")),
    ("鳄梨", "Persea americana", ("鳄梨", "牛油果", "avocado", "persea americana")),
    ("番荔枝", "Annona squamosa", ("番荔枝", "sugar apple", "sweetsop", "annona squamosa")),
    ("番石榴", "Psidium guajava", ("番石榴", "guava", "psidium guajava")),
    ("红毛丹", "Nephelium lappaceum", ("红毛丹", "rambutan", "nephelium lappaceum")),
    ("黄皮", "Clausena lansium", ("黄皮", "wampee", "wampi", "clausena lansium")),
    ("火龙果", "Selenicereus undatus", ("火龙果", "dragon fruit", "pitaya", "selenicereus undatus", "hylocereus undatus")),
    ("荔枝", "Litchi chinensis", ("荔枝", "litchi", "lychee", "litchi chinensis")),
    ("榴莲", "Durio zibethinus", ("榴莲", "durian", "durio zibethinus")),
    ("龙眼", "Dimocarpus longan", ("龙眼", "longan", "dimocarpus longan")),
    ("芒果", "Mangifera indica", ("芒果", "mango", "mangifera indica")),
    ("腰果", "Anacardium occidentale", ("腰果", "cashew", "anacardium occidentale")),
)


def genome_resource_text(resources):
    species_keys = {
        scientific_name: key
        for key, scientific_name in (
            ("pineapple", "Ananas comosus"),
            ("passionfruit", "Passiflora edulis"),
            ("avocado", "Persea americana"),
            ("sugarapple", "Annona squamosa"),
            ("guava", "Psidium guajava"),
            ("rambutan", "Nephelium lappaceum"),
            ("wampee", "Clausena lansium"),
            ("dragonfruit", "Selenicereus undatus"),
            ("litchi", "Litchi chinensis"),
            ("durian", "Durio zibethinus"),
            ("longan", "Dimocarpus longan"),
            ("mango", "Mangifera indica"),
            ("cashew", "Anacardium occidentale"),
        )
    }
    blocks = []
    for chinese_name, scientific_name, _aliases in resources:
        encoded_name = urllib.parse.quote(scientific_name)
        datasets_url = (
            "https://www.ncbi.nlm.nih.gov/datasets/genome/?taxon="
            + encoded_name
        )
        assembly_query = urllib.parse.quote(f'"{scientific_name}"[Organism]')
        assembly_url = (
            "https://www.ncbi.nlm.nih.gov/assembly/?term=" + assembly_query
        )
        filename = scientific_name.lower().replace(" ", "_") + "_genome.zip"
        catalog_url = (
            "https://www.tfruitllm.com/genomes.html?species="
            + species_keys[scientific_name]
        )
        blocks.append(
            f"{chinese_name}（{scientific_name}）\n"
            f"TropicalfruitLLM 全部基因组版本目录：{catalog_url}\n"
            f"NCBI Datasets 基因组与在线下载：{datasets_url}\n"
            f"NCBI Assembly 记录：{assembly_url}\n"
            "NCBI Datasets 命令行下载："
            f'datasets download genome taxon "{scientific_name}" '
            f'--include genome,gff3,rna,cds,protein --filename {filename}'
        )
    notice = (
        "\n\n模型版本说明：TropicalfruitLLM v1.0 基于文献、问答与多组学证据微调，"
        "模型权重未绑定某一个统一的基因组 FASTA 版本，因此不存在单一的“模型使用基因组”。"
        "同一物种可能有多个品种和组装版本。下载前请在 "
        "NCBI Datasets 页面核对 Assembly accession、品种、组装层级、"
        "注释情况和发布日期，不要默认第一条记录就是最适合的参考基因组。"
    )
    return "\n\n".join(blocks) + notice


def match_genome_resources(text):
    """Match the longest non-overlapping species names in a query."""
    candidates = []
    for resource_index, resource in enumerate(GENOME_RESOURCES):
        for alias in resource[2]:
            start = text.find(alias)
            while start >= 0:
                candidates.append(
                    (len(alias), start, start + len(alias), resource_index)
                )
                start = text.find(alias, start + 1)
    occupied = []
    selected = []
    for _length, start, end, resource_index in sorted(
        candidates, reverse=True
    ):
        if any(start < used_end and end > used_start for used_start, used_end in occupied):
            continue
        occupied.append((start, end))
        if resource_index not in selected:
            selected.append(resource_index)
    return [GENOME_RESOURCES[index] for index in sorted(selected)]


_PUBMED_CACHE = {}


def pubmed_query(question):
    """Build a conservative PubMed query from a supported species and topic."""
    lowered = question.casefold()
    species = match_genome_resources(lowered)
    if not species:
        return ""
    scientific_name = species[0][1]
    topic_groups = (
        (("炭疽", "anthracnose"), "anthracnose[Title/Abstract] OR Colletotrichum[Title/Abstract]"),
        (("霜疫", "downy blight"), '"downy blight"[Title/Abstract] OR Peronophythora[Title/Abstract]'),
        (("白粉", "powdery mildew"), '"powdery mildew"[Title/Abstract]'),
        (("病害", "疾病", "病原", "disease", "pathogen", "infection"),
         '"plant disease"[Title/Abstract] OR pathogen[Title/Abstract] OR infection[Title/Abstract] OR anthracnose[Title/Abstract] OR Colletotrichum[Title/Abstract]'),
        (("胁迫", "stress"), "stress"),
        (("基因", "gene"), "gene OR transcriptome"),
        (("代谢", "metabol"), "metabolite OR metabolomics"),
        (("发育", "成熟", "development", "ripening"),
         "development OR ripening"),
    )
    topic = next(
        (query for markers, query in topic_groups if any(marker in lowered for marker in markers)),
        "",
    )
    organism = f'"{scientific_name}"[Title/Abstract]'
    query = f"{organism} AND ({topic})" if topic else organism
    if any(marker in lowered for marker in ("病害", "疾病", "病原", "disease", "pathogen", "infection")):
        query += " NOT (human[Title/Abstract] OR mice[Title/Abstract] OR mouse[Title/Abstract] OR rat[Title/Abstract] OR cancer[Title/Abstract] OR inflammatory[Title/Abstract] OR mangiferin[Title])"
    return query


def retrieve_pubmed(question, limit=6):
    """Retrieve real PubMed titles and identifiers; fail closed on network errors."""
    query = pubmed_query(question)
    if not query:
        return []
    cache_key = (query, limit)
    if cache_key in _PUBMED_CACHE:
        return _PUBMED_CACHE[cache_key]
    try:
        disease_question = any(marker in question.casefold() for marker in (
            "病害", "疾病", "病原", "disease", "pathogen", "infection",
        ))
        candidate_limit = max(limit * 4, 20) if disease_question else limit
        search_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urllib.parse.urlencode({
            "db": "pubmed", "retmode": "json", "retmax": str(candidate_limit),
            "sort": "relevance", "term": query,
        })
        request = urllib.request.Request(search_url, headers={"User-Agent": "TFruitLLM/1.0 literature retrieval"})
        with urllib.request.urlopen(request, timeout=12) as response:
            identifiers = json.load(response).get("esearchresult", {}).get("idlist", [])
        if not identifiers:
            _PUBMED_CACHE[cache_key] = []
            return []
        summary_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + urllib.parse.urlencode({
            "db": "pubmed", "retmode": "json", "id": ",".join(identifiers),
        })
        request = urllib.request.Request(summary_url, headers={"User-Agent": "TFruitLLM/1.0 literature retrieval"})
        with urllib.request.urlopen(request, timeout=12) as response:
            result = json.load(response).get("result", {})
        references = []
        disease_title = re.compile(
            r"disease|pathogen|infect|anthracnose|colletotrichum|fusarium|"
            r"leaf spot|fruit rot|dieback|mildew|blight|virus|viroid|bacter|"
            r"cephaleuros|malformation|resistance",
            re.I,
        )
        non_plant_disease = re.compile(
            r"hepatitis|anti-viral|antiviral|infectious diseases|human|patient|"
            r"carcinoma|cancer|tumou?r|extract.*activity",
            re.I,
        )
        matched_species = match_genome_resources(question.casefold())
        species_title_markers = []
        if matched_species:
            scientific = matched_species[0][1].casefold()
            species_title_markers.extend((scientific, scientific.split()[0]))
            species_title_markers.extend(
                alias.casefold() for alias in matched_species[0][2]
                if alias.isascii() and len(alias) >= 4
            )
        for pmid in identifiers:
            item = result.get(pmid) or {}
            title = re.sub(r"\s+", " ", str(item.get("title", ""))).strip().rstrip(".")
            if not title:
                continue
            if disease_question and not disease_title.search(title):
                continue
            if disease_question and non_plant_disease.search(title):
                continue
            if disease_question and not any(
                marker in title.casefold() for marker in species_title_markers
            ):
                continue
            references.append({
                "pmid": pmid,
                "title": title,
                "year": str(item.get("pubdate", ""))[:4],
                "journal": str(item.get("fulljournalname", "")).strip(),
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            })
            if len(references) >= limit:
                break
        _PUBMED_CACHE[cache_key] = references
        return references
    except Exception as error:
        print("[TFruitLLM] PubMed retrieval unavailable:", error, flush=True)
        return []


def literature_context(references):
    if not references:
        return ""
    lines = ["以下是实时检索到的PubMed题录。只能引用这些题录，不得创造其他文献："]
    for index, item in enumerate(references, 1):
        lines.append(
            f"[{index}] {item['title']}. {item['journal']} ({item['year']}). "
            f"PMID {item['pmid']}; {item['url']}"
        )
    return "\n".join(lines)


def answer_text(body):
    try:
        data = json.loads(body.decode("utf-8"))
        return str(
            data.get("choices", [{}])[0].get("message", {}).get("content", "")
        )
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, IndexError):
        return ""


def is_list_question(question):
    markers = ("主要", "有哪些", "列举", "分别", "包括", "which", "list", "main")
    return any(marker in question.casefold() for marker in markers)


def is_yes_no_question(question):
    lowered = question.casefold().strip()
    return bool(
        re.search(r"(?:吗|么)[？?]?$", lowered)
        or any(marker in lowered for marker in (
            "是否", "有没有", "能否", "可否", "是不是", "did ",
            "does ", "do ", "is there", "are there", "can ", "could ",
        ))
    )


def location_focus_terms(question):
    locations = (
        "中国", "海南", "云南", "广东", "广西", "台湾", "香港", "澳门",
        "东南亚", "泰国", "马来西亚", "印度尼西亚", "菲律宾", "越南",
        "印度", "澳大利亚", "美国", "非洲", "亚洲", "欧洲",
    )
    return [location for location in locations if location in question]


def requested_language(question):
    cjk_count = len(re.findall(r"[\u3400-\u9fff]", question))
    latin_count = len(re.findall(r"[A-Za-z]", question))
    return "zh" if cjk_count >= max(1, latin_count // 3) else "en"


def answer_uses_wrong_language(question, content):
    cjk_count = len(re.findall(r"[\u3400-\u9fff]", content))
    latin_count = len(re.findall(r"[A-Za-z]", content))
    if requested_language(question) == "en":
        return cjk_count > max(4, latin_count // 12)
    return cjk_count < max(12, latin_count // 8)


def response_finish_reason(body):
    try:
        data = json.loads(body.decode("utf-8"))
        return str(data.get("choices", [{}])[0].get("finish_reason", ""))
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, IndexError):
        return ""


def answer_quality_issues(question, body):
    """Apply one consistent quality contract to every generated answer."""
    content = answer_text(body).strip()
    if not content:
        return ["empty"]
    issues = []
    if answer_uses_wrong_language(question, content):
        issues.append("wrong_language")
    if response_finish_reason(body).casefold() == "length":
        issues.append("truncated")
    without_citations = re.sub(r"\[(?:P|R)?\d+\]", "", content).rstrip()
    if without_citations and without_citations[-1] not in "。！？；.!?）)]】”’\"'":
        issues.append("unfinished_sentence")
    compact_length = len(re.sub(r"\s+", "", without_citations))
    # A bare trailing "2." is a truncation marker, not a completed item.
    item_count = len(re.findall(r"(?m)^\s*\d+[.、]\s*\S+", content))
    first_paragraph = re.split(r"\n\s*\n", without_citations, maxsplit=1)[0]
    focus_locations = location_focus_terms(question)
    if any(location not in without_citations for location in focus_locations):
        issues.append("missing_location_focus")
    if is_yes_no_question(question):
        direct_markers = (
            "有", "没有", "是", "不是", "可以", "不能", "存在", "尚未",
            "目前", "已经", "尚无", "yes", "no", "there is", "there are",
        )
        location_is_direct = not focus_locations or any(
            location in first_paragraph for location in focus_locations
        )
        if not location_is_direct or not any(
            marker in first_paragraph.casefold() for marker in direct_markers
        ):
            issues.append("missing_direct_answer")
    if is_list_question(question):
        if item_count < 4:
            issues.append("too_few_items")
        if compact_length < 360:
            issues.append("too_short")
    else:
        if 0 < item_count < 3:
            issues.append("incomplete_enumeration")
        if compact_length < 180:
            issues.append("too_short")
    return issues


def repair_instruction(question, issues):
    """Request a complete rewrite tailored to the question type."""
    common = (
        "上一版回答存在质量问题（" + ", ".join(issues) + "）。请丢弃上一版，"
        "从头完整重写，只回答原问题，不要解释修订过程，不要重复用户问题。"
    )
    if requested_language(question) == "en":
        common += (
            "Answer entirely in English. Do not use Chinese sentences or Chinese headings. "
        )
    else:
        common += "本轮必须仅使用中文回答，专业拉丁学名和英文缩写除外。"
    if "missing_direct_answer" in issues or "missing_location_focus" in issues:
        common += (
            "这是判断或地域焦点问题。第一句话必须直接给出‘有／没有／目前可以／"
            "尚无’等明确结论，并原样包含问题中的地点；随后再说明地区、规模、条件"
            "和限制，不能用物种定义或一般科普替代答案。"
        )
    if is_list_question(question):
        return common + (
            "先用一段话概括，再用1.至6.列出六个主要条目；每项写2至3句话，"
            "说明名称、原因或机制、典型表现及影响，全文约500至900个中文字符。"
            "保证最后一句完整结束，不得只展开第一项。仅在实时PubMed题录直接支持"
            "陈述时使用[1]、[2]格式标注。"
        )
    return common + (
        "采用学术问答风格，用2至4个连贯段落说明定义、来源或结构、主要性质及"
        "生物学意义，全文约250至500个中文字符；不要使用1.、2.等编号列表，最后"
        "一句必须完整结束。仅在实时"
        "PubMed题录直接支持陈述时使用[1]、[2]格式标注。"
    )


def needs_continuation(body):
    """Continue on a token stop or a false EOS in the middle of a sentence."""
    if response_finish_reason(body).casefold() == "length":
        return True
    content = re.sub(
        r"\[(?:P|R)?\d+\]\s*$", "", answer_text(body).strip()
    ).rstrip()
    if re.search(r"(?m)^\s*\d+[.、]\s*$", content):
        return True
    return bool(content) and content[-1] not in "。！？；.!?）)]】”’\"'"


def trim_incomplete_tail(content):
    """Last-resort guarantee: never expose a visibly truncated final clause."""
    value = re.sub(
        r"(?m)\n\s*\d+[.、]\s*$", "", str(content).rstrip()
    ).rstrip()
    if not value or value[-1] in "。！？；.!?）)]】”’\"'":
        return value
    terminal_positions = [value.rfind(mark) for mark in "。！？.!?"]
    last_terminal = max(terminal_positions)
    # Preserve the substantive answer only when a complete sentence exists;
    # otherwise leave it for upstream repair rather than returning nothing.
    if last_terminal >= max(40, len(value) // 3):
        return value[:last_terminal + 1].rstrip()
    return value


def merge_completions(first_body, continuation_body):
    """Join a continuation to the original OpenAI-compatible response."""
    try:
        first = json.loads(first_body.decode("utf-8"))
        continuation = json.loads(continuation_body.decode("utf-8"))
        first_choice = first.get("choices", [{}])[0]
        next_choice = continuation.get("choices", [{}])[0]
        first_message = first_choice.get("message") or {}
        next_message = next_choice.get("message") or {}
        original = re.sub(
            r"(?m)\n\s*\d+[.、]\s*$", "",
            str(first_message.get("content", "")).rstrip(),
        ).rstrip()
        extra = str(next_message.get("content", "")).lstrip()
        if extra:
            separator = "" if original and not original.endswith(("。", ".", "！", "？")) else "\n\n"
            first_message["content"] = original + separator + extra
        first_choice["finish_reason"] = next_choice.get("finish_reason", "stop")
        return encode_json(first)
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, IndexError):
        return first_body


def normalize_answer(body, references=None):
    """Remove rigid step labels even when the upstream model ignores style rules."""
    chinese_numbers = {
        "一": "1", "二": "2", "三": "3", "四": "4", "五": "5",
        "六": "6", "七": "7", "八": "8", "九": "9", "十": "10",
    }
    try:
        data = json.loads(body.decode("utf-8"))
        # Upstream RAG citations are frequently broad topical matches rather
        # than claim-level evidence. Do not expose their numbering as if it
        # had been verified against the answer.
        data.pop("citations", None)
        for choice in data.get("choices", []):
            message = choice.get("message") or {}
            content = message.get("content")
            if not isinstance(content, str):
                continue
            content = re.sub(
                r"(?i)\bstep\s*(\d+)\s*(?:[—–\-:：]\s*)?",
                lambda match: "\n\n" + match.group(1) + ". ",
                content,
            )
            content = re.sub(
                r"步骤\s*([一二三四五六七八九十\d]+)\s*(?:[—–\-:：]\s*)?",
                lambda match: "\n\n" + chinese_numbers.get(
                    match.group(1), match.group(1)
                ) + ". ",
                content,
            )
            content = re.sub(r"\n{3,}", "\n\n", content).strip()
            content = trim_incomplete_tail(content)
            content = re.sub(r"\[(?:P|R)\d+\]", "", content)
            reference_count = len(references or [])
            content = re.sub(
                r"\[(\d+)\]",
                lambda match: match.group(0)
                if 1 <= int(match.group(1)) <= reference_count else "",
                content,
            )
            content = re.sub(r" {2,}", " ", content)
            if references and "相关PubMed文献（实时检索，供核验）" not in content:
                bibliography = ["相关PubMed文献（实时检索，供核验）："]
                for index, item in enumerate(references, 1):
                    bibliography.append(
                        f"[{index}] {item['title']}. {item['journal']} "
                        f"({item['year']}). PMID: {item['pmid']}. {item['url']}"
                    )
                content += "\n\n" + "\n".join(bibliography)
            message["content"] = content
        return encode_json(data)
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return body


class handler(BaseHTTPRequestHandler):
    def send_body(
        self,
        status,
        body,
        content_type="application/json; charset=utf-8",
    ):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("X-TFruitLLM-Proxy", "cloud-function-python")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Authorization",
        )
        self.send_header("X-TFruitLLM-Proxy", "cloud-function-python")
        self.end_headers()

    def do_POST(self):
        endpoint = os.getenv("SUGON_CHAT_URL", "").strip()
        if not endpoint:
            self.send_body(
                503,
                encode_json({"error": "SUGON_CHAT_URL is not configured."}),
            )
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            request_data = json.loads(self.rfile.read(length).decode("utf-8"))
            messages = request_data.get("messages", [])

            if not messages:
                question = str(request_data.get("question", "")).strip()
                if question:
                    messages = [{"role": "user", "content": question}]

            if not messages:
                self.send_body(
                    400,
                    encode_json({"error": "A research question is required."}),
                )
                return

            # The proxy owns the single system prompt. Ignore any system
            # messages supplied by browsers or older cached frontends so the
            # upstream chat template always receives the system message first.
            conversation_messages = [
                {
                    "role": message.get("role"),
                    "content": str(message.get("content", "")).strip(),
                }
                for message in messages
                if isinstance(message, dict)
                and message.get("role") in {"user", "assistant"}
                and str(message.get("content", "")).strip()
            ]
            if not any(
                message.get("role") == "user"
                and str(message.get("content", "")).strip()
                for message in conversation_messages
            ):
                self.send_body(
                    400,
                    encode_json({"error": "A research question is required."}),
                )
                return

            # Keep the recent conversation instead of forwarding only the
            # latest question. Work backwards so follow-up questions retain
            # their nearest context while staying within the model's context
            # window. The final list remains in chronological order.
            recent_messages = []
            recent_characters = 0
            for message in reversed(conversation_messages):
                content_length = len(message["content"])
                if recent_messages and recent_characters + content_length > 8000:
                    break
                recent_messages.append(message)
                recent_characters += content_length
                if len(recent_messages) >= 10:
                    break
            recent_messages.reverse()

            last_user_text = next(
                (
                    str(message.get("content", "")).strip().lower()
                    for message in reversed(messages)
                    if message.get("role") == "user"
                ),
                "",
            )
            greeting_replies = {
                "你好": "你好！请问有什么热带果树研究问题需要帮助？",
                "您好": "您好！请问有什么热带果树研究问题需要帮助？",
                "你好吗": "我很好，谢谢！请问有什么热带果树研究问题需要帮助？",
                "hello": "Hello! How can I help with your tropical fruit research?",
                "hi": "Hello! How can I help with your tropical fruit research?",
                "hey": "Hello! How can I help with your tropical fruit research?",
            }

            identity_questions = {
                "你是谁",
                "你是谁？",
                "你是什么模型",
                "你是什么模型？",
                "who are you",
                "who are you?",
                "what model are you",
                "what model are you?",
            }
            if last_user_text in identity_questions:
                identity_answer = (
                    "我是 TropicalfruitLLM v1.0，一个面向热带果树生物学"
                    "与育种研究的领域大语言模型。本项目当前覆盖的"
                    "13个物种是：菠萝、百香果、鳄梨、番荔枝、番石榴、红毛丹、"
                    "黄皮、火龙果、荔枝、榴莲、龙眼、芒果和腰果。"
                )
                self.send_body(
                    200,
                    encode_json(
                        {
                            "model": "TropicalfruitLLM-verified-identity",
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": identity_answer,
                                    },
                                    "finish_reason": "stop",
                                }
                            ],
                        }
                    ),
                )
                return

            genome_terms = ("基因组", "genome", "assembly", "组装")
            if any(term in last_user_text for term in genome_terms):
                matched_resources = match_genome_resources(last_user_text)
                if not matched_resources and any(
                    term in last_user_text
                    for term in ("13个物种", "13种", "全部", "all species")
                ):
                    matched_resources = list(GENOME_RESOURCES)
                if matched_resources:
                    self.send_body(
                        200,
                        encode_json(
                            {
                                "model": "TropicalfruitLLM-genome-resources",
                                "choices": [
                                    {
                                        "index": 0,
                                        "message": {
                                            "role": "assistant",
                                            "content": genome_resource_text(
                                                matched_resources
                                            ),
                                        },
                                        "finish_reason": "stop",
                                    }
                                ],
                            }
                        ),
                    )
                    return

            if last_user_text in greeting_replies:
                self.send_body(
                    200,
                    encode_json(
                        {
                            "model": "TFruitLLM",
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": greeting_replies[last_user_text],
                                    },
                                    "finish_reason": "stop",
                                }
                            ],
                        }
                    ),
                )
                return

            # Deterministic correction for a repeatedly hallucinated
            # species–metabolite association. Keep this outside the model so
            # a confident completion cannot override the verified evidence.
            longan_terms = ("龙眼", "longan", "dimocarpus longan")
            mangiferin_terms = ("芒果苷", "mangiferin")
            if any(term in last_user_text for term in longan_terms) and any(
                term in last_user_text for term in mangiferin_terms
            ):
                answer = (
                    "目前没有可靠证据证明龙眼（Dimocarpus longan）果肉、"
                    "果皮或种子中含有芒果苷（mangiferin）。已发表的龙眼"
                    "成分研究主要报道没食子酸、鞣花酸、柯里拉京、表儿茶素、"
                    "槲皮素和原花青素等，现有综述的化合物清单中未列出"
                    "芒果苷。因此严谨的结论是‘尚未发现确证报道’，"
                    "而不是断言绝对不存在。如需实验确认，应使用芒果苷"
                    "标准品进行靶向 LC–MS/MS 或 HPLC 鉴定。可核验来源："
                    "Food Science and Human Wellness 9 (2020) 95–102，"
                    "DOI 10.1016/j.fshw.2020.03.001；PMCID PMC6568221。"
                )
                self.send_body(
                    200,
                    encode_json(
                        {
                            "model": "TFruitLLM-verified-guard",
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": answer,
                                    },
                                    "finish_reason": "stop",
                                }
                            ],
                        }
                    ),
                )
                return

            pubmed_references = retrieve_pubmed(last_user_text)
            retrieved_literature = literature_context(pubmed_references)
            payload = encode_json(
                {
                    "model": "TFruitLLM",
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "你是 TropicalfruitLLM v1.0，一位严谨、自然的热带果树研究助手。"
                                "使用与用户相同的语言，直接给出准确、可读的生物学答案。"
                                "对话历史仅用于理解指代和承接上下文。回答时只处理用户本轮"
                                "新增的问题或要求；除非用户明确要求总结，否则不要复述用户"
                                "的问题、上一轮答案、研究背景或已经给出的条目。若本轮只是"
                                "要求补充、比较、解释其中一项，直接给出新增内容。"
                                "简单问题用简洁段落；需要列举时用 1.、2.、3.，每项写名称和作用。"
                                "项目范围严格为菠萝、百香果、鳄梨、番荔枝、番石榴、红毛丹、"
                                "黄皮、火龙果、荔枝、榴莲、龙眼、芒果和腰果。"
                                "若被问到模型使用哪版基因组，必须明确回答：模型权重未绑定单一"
                                "基因组组装版本；涉及具体分析时应引用实际采用的 Assembly accession。"
                                "只陈述有把握的内容；没有可靠来源时不生成具体文献或数据库编号。"
                                "回答采用学术问答风格：先用一个完整段落概括核心结论，再展开"
                                "必要的机制、症状、影响或应用信息，避免只有一句话的简略回答。"
                                "‘是什么’‘属于什么’等概念解释题使用2至4个连贯段落，不要添加"
                                "只有第1项的编号列表，也不要为了拉长篇幅罗列无关功效。"
                                "‘有吗’‘是否’‘能否’等判断题必须在第一句话直接回答有、没有、"
                                "可以或尚无，并保留用户提到的国家或地区；随后再解释条件和限制，"
                                "不得用物种定义或一般背景知识代替直接结论。"
                                "对于‘主要有哪些’‘列举’等问题，完整列出4至8个有依据的主要条目，"
                                "不要先给总清单再只展开第1项。每项必须用1.、2.、3.编号，每项写"
                                "2至3句话并保持相近的详细程度；全文通常不少于500个中文字符。"
                                "回答果树病害问题时，先列侵染性病害；冷害、日灼、裂果、缺素等"
                                "属于生理障碍，必须另设‘生理障碍’说明，不得混作病害。"
                                "若实时PubMed题录与某项陈述直接相关，可在该句末尾按题录顺序"
                                "标注[1]、[2]；不得使用[P1]格式，不得标注不存在的编号。题录由"
                                "系统在回答后折叠展示，仅用于进一步核验，不能据此虚构实验结果。"
                                + (
                                    "This turn must be answered entirely in English. Do not use Chinese headings or sentences."
                                    if requested_language(last_user_text) == "en"
                                    else "本轮必须使用中文回答，专业拉丁学名和通用英文缩写除外。"
                                )
                                + ("\n\n" + retrieved_literature if retrieved_literature else "")
                            ),
                        },
                        *recent_messages,
                    ],
                    "temperature": min(
                        float(request_data.get("temperature", 0.2)), 0.2
                    ),
                    "max_tokens": min(
                        max(int(request_data.get("max_tokens", 2048)), 1536),
                        2048,
                    ),
                    "stream": False,
                }
            )

            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            api_key = os.getenv("SUGON_API_KEY", "").strip()
            if api_key:
                headers["Authorization"] = "Bearer " + api_key

            upstream_request = urllib.request.Request(
                endpoint,
                data=payload,
                headers=headers,
                method="POST",
            )

            # Temporary workaround for the untrusted certificate chain on the
            # current SCNet public endpoint. Remove after SCNet fixes TLS.
            insecure_ssl_context = ssl._create_unverified_context()
            with urllib.request.urlopen(
                upstream_request,
                context=insecure_ssl_context,
                timeout=180,
            ) as upstream:
                raw_body = upstream.read()
                upstream_status = upstream.status
                content_type = upstream.headers.get(
                    "Content-Type",
                    "application/json; charset=utf-8",
                )

            # Validate the generated answer, not merely the request. A first
            # rewrite can still inherit the same structural defect, so check
            # the rewritten result once more before returning it.
            for _rewrite_attempt in range(2):
                quality_issues = answer_quality_issues(
                    last_user_text, raw_body
                )
                if not quality_issues:
                    break
                retry_data = json.loads(payload.decode("utf-8"))
                retry_data["messages"].extend([
                    {
                        "role": "assistant",
                        "content": answer_text(raw_body),
                    },
                    {
                        "role": "user",
                        "content": repair_instruction(
                            last_user_text, quality_issues
                        ),
                    },
                ])
                retry_request = urllib.request.Request(
                    endpoint,
                    data=encode_json(retry_data),
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(
                    retry_request,
                    context=insecure_ssl_context,
                    timeout=180,
                ) as upstream:
                    raw_body = upstream.read()
                    upstream_status = upstream.status
                    content_type = upstream.headers.get(
                        "Content-Type",
                        "application/json; charset=utf-8",
                    )

            # A rewrite handles semantic or formatting defects. Continuation
            # then repairs either an explicit token stop or a false EOS in the
            # middle of a sentence or an incomplete numbered list. Bound the
            # repair loop to avoid unbounded upstream calls.
            for _attempt in range(3):
                remaining_issues = answer_quality_issues(
                    last_user_text, raw_body
                )
                incomplete_list = is_list_question(last_user_text) and (
                    "too_few_items" in remaining_issues
                )
                if not needs_continuation(raw_body) and not incomplete_list:
                    break
                if incomplete_list:
                    continuation_instruction = (
                        "上一回答的编号列表尚未完成。不要重复已有内容，直接从下一个"
                        "缺失编号继续，补足到至少六个实质条目；每项2至3句话，并以"
                        "完整句子结束。"
                    )
                else:
                    continuation_instruction = (
                        "上一回答在句子中途停止。只从被截断的位置继续完成，不要重写"
                        "或重复已经出现的内容；完成剩余段落，并以完整句子结束。"
                    )
                continuation_data = json.loads(payload.decode("utf-8"))
                continuation_data["messages"].extend([
                    {
                        "role": "assistant",
                        "content": answer_text(raw_body),
                    },
                    {
                        "role": "user",
                        "content": continuation_instruction,
                    },
                ])
                continuation_request = urllib.request.Request(
                    endpoint,
                    data=encode_json(continuation_data),
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(
                    continuation_request,
                    context=insecure_ssl_context,
                    timeout=180,
                ) as upstream:
                    continuation_body = upstream.read()
                    upstream_status = upstream.status
                    content_type = upstream.headers.get(
                        "Content-Type",
                        "application/json; charset=utf-8",
                    )
                raw_body = merge_completions(raw_body, continuation_body)

            response_body = normalize_answer(raw_body, pubmed_references)
            self.send_body(upstream_status, response_body, content_type)

        except urllib.error.HTTPError as error:
            body = error.read()
            self.send_body(
                error.code,
                body
                or encode_json({"error": "TFruitLLM upstream request failed."}),
            )
        except Exception as error:
            self.send_body(
                502,
                encode_json(
                    {
                        "error": "TFruitLLM proxy request failed.",
                        "detail": str(error),
                    }
                ),
            )
