import os
import json
import re
import ast
import random
from groq import Groq
from pypdf import PdfReader
from docx import Document
from pptx import Presentation
from PIL import Image
import pytesseract

client = Groq(api_key=os.getenv('GROQ_API_KEY'))


def safe_parse_dict(value):
    """Parse a string into a dict using JSON first, then ast.literal_eval as fallback."""
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    # Try JSON first
    try:
        parsed = json.loads(value)
        if isinstance(parsed, dict):
            return parsed
    except (json.JSONDecodeError, ValueError):
        pass
    # Fallback: try Python literal eval (handles single-quoted dicts like {'key': 'value'})
    try:
        parsed = ast.literal_eval(value)
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, SyntaxError):
        pass
    return {}


def clean_extracted_text(text):
    text = str(text or '')
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def extract_text_from_file(file):
    text = ""
    try:
        filename = file.name.lower()
        if filename.endswith('.pdf'):
            reader = PdfReader(file)
            for page in reader.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"
        elif filename.endswith('.docx'):
            doc = Document(file)
            for para in doc.paragraphs:
                para_text = para.text.strip()
                if para_text:
                    text += para_text + "\n"
        elif filename.endswith('.pptx'):
            prs = Presentation(file)
            for slide_index, slide in enumerate(prs.slides, start=1):
                slide_lines = []
                for shape in slide.shapes:
                    if hasattr(shape, "text"):
                        shape_text = shape.text.strip()
                        if shape_text and len(shape_text) > 1:
                            slide_lines.append(shape_text)
                if slide_lines:
                    text += f"\nSlide {slide_index}:\n"
                    text += "\n".join(slide_lines) + "\n"
        elif filename.endswith(('.png', '.jpg', '.jpeg', '.webp')):
            image = Image.open(file)
            text = pytesseract.image_to_string(image)
        else:
            content = file.read()
            if isinstance(content, bytes):
                text = content.decode('utf-8', errors='replace')
            else:
                text = str(content)
        return clean_extracted_text(text)
    except Exception as e:
        print(f"Error parsing file: {e}")
        return ""


def clean_json_text(raw_text):
    if not raw_text:
        return ""
    text = raw_text.strip()
    text = re.sub(r"^```(?:json)?", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"```$", "", text).strip()
    return text


def extract_json_array_or_object(raw_text):
    text = clean_json_text(raw_text)
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    array_match = re.search(r'(\[\s*{.*}\s*\])', text, re.DOTALL)
    if array_match:
        try:
            return json.loads(array_match.group(1))
        except Exception:
            pass
    object_match = re.search(r'(\{\s*".*"\s*:.*\})', text, re.DOTALL)
    if object_match:
        try:
            return json.loads(object_match.group(1))
        except Exception:
            pass
    return None


def parse_choice_string(raw_text):
    if not isinstance(raw_text, str):
        return []
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    parsed = []
    for line in lines:
        match = re.match(r'^[A-Da-d]\s*[\).:-]\s*(.+)$', line)
        if match:
            parsed.append(match.group(1).strip())
            continue
        match = re.match(r'^([A-Da-d])\s+(.+)$', line)
        if match:
            parsed.append(match.group(2).strip())
            continue
        if '|' in line and line.count('|') == 3:
            parts = [part.strip() for part in line.split('|') if part.strip()]
            if len(parts) == 4:
                parsed = parts
                continue
        parsed.append(line)
    return parsed


def parse_matching_string(raw_text):
    if not isinstance(raw_text, str):
        return None
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    left = []
    right = []
    for line in lines:
        if '->' in line:
            parts = [part.strip() for part in line.split('->', 1)]
        elif ':' in line and line.count(':') == 1:
            parts = [part.strip() for part in line.split(':', 1)]
        elif '-' in line and line.count('-') == 1:
            parts = [part.strip() for part in line.split('-', 1)]
        else:
            continue
        if len(parts) == 2:
            left.append(parts[0])
            right.append(parts[1])
    if left and right and len(left) == len(right):
        return {"left": left, "right": right}
    return None


def generate_answer_variations(answer):
    if not answer or len(answer.strip()) < 2:
        return []
    answer = str(answer).strip()
    variations = [answer]
    variations.append(answer.lower())
    variations.append(answer.title())
    clean = re.sub(r'[^\w\s]', '', answer).strip()
    if clean and clean != answer:
        variations.append(clean)
        variations.append(clean.lower())
    normalized = re.sub(r'\s+', ' ', answer).strip()
    if normalized != answer:
        variations.append(normalized)
        variations.append(normalized.lower())
    seen = set()
    unique_variations = []
    for v in variations:
        v_clean = v.strip()
        if v_clean and len(v_clean) >= 2 and v_clean not in seen:
            seen.add(v_clean)
            unique_variations.append(v_clean)
    return unique_variations


def normalize_questions(questions, allowed_types=None):
    if not allowed_types:
        allowed_types = ["mcq", "true_false", "identification", "fill_blank", "matching"]
    
    allowed_set = set(allowed_types)
    normalized = []

    for q in questions:
        raw_type = str(q.get("type") or q.get("question_type") or "").strip().lower()
        
        if raw_type in ["mpq", "mcq", "multiple_choice", "multiple choice", "multiple-choice"]:
            q_type = "mcq"
        elif raw_type in ["true_false", "true false", "true/false", "true-false"]:
            q_type = "true_false"
        elif raw_type in ["identification", "short_answer", "short answer"]:
            q_type = "identification"
        elif raw_type in ["fill_blank", "fill blank", "fill-in-the-blank", "fill in the blank", "fill_in_the_blank"]:
            q_type = "fill_blank"
        elif raw_type in ["matching", "match", "matching_pair"]:
            q_type = "matching"
        else:
            q_type = "mcq"

        if q_type not in allowed_set:
            continue

        if q_type == "flashcard":
            continue

        raw_choices = q.get("choices", [])
        
        if isinstance(raw_choices, str):
            if q_type in ["mcq", "true_false"]:
                parsed = parse_choice_string(raw_choices)
                raw_choices = parsed if len(parsed) >= 2 else [raw_choices]
            elif q_type == "matching":
                parsed_match = parse_matching_string(raw_choices)
                raw_choices = parsed_match if parsed_match else [raw_choices]
            else:
                raw_choices = [line.strip() for line in raw_choices.splitlines() if line.strip()]

        if isinstance(raw_choices, dict):
            if q_type in ["mcq", "true_false"]:
                raw_choices = raw_choices.get("options", raw_choices.get("choices", []))
            elif q_type == "matching":
                raw_choices = {"left": raw_choices.get("left", []), "right": raw_choices.get("right", [])}
            else:
                raw_choices = raw_choices.get("choices", [])

        if isinstance(raw_choices, list) and len(raw_choices) == 1 and isinstance(raw_choices[0], str):
            if q_type == "matching":
                parsed_match = parse_matching_string(raw_choices[0])
                raw_choices = parsed_match if parsed_match else raw_choices
            else:
                parsed = parse_choice_string(raw_choices[0])
                if len(parsed) >= 2:
                    raw_choices = parsed

        if isinstance(raw_choices, list) and q_type == "matching":
            left_items, right_items = [], []
            for item in raw_choices:
                if isinstance(item, dict):
                    if "left" in item and "right" in item: left_items.append(item["left"]); right_items.append(item["right"])
                    elif "term" in item and "definition" in item: left_items.append(item["term"]); right_items.append(item["definition"])
                elif isinstance(item, (list, tuple)) and len(item) >= 2: left_items.append(item[0]); right_items.append(item[1])
                elif isinstance(item, str):
                    parsed_match = parse_matching_string(item)
                    if parsed_match: left_items.extend(parsed_match["left"]); right_items.extend(parsed_match["right"])
            raw_choices = {"left": left_items, "right": right_items}

        if isinstance(raw_choices, list) and q_type in ["mcq", "true_false"]:
            normalized_choices = []
            for choice in raw_choices:
                if isinstance(choice, dict) and "text" in choice: normalized_choices.append(str(choice["text"]).strip())
                else: normalized_choices.append(str(choice).strip())
            raw_choices = normalized_choices

        item = {
            "question": str(q.get("question", "")).strip(),
            "type": q_type,
            "choices": raw_choices,
            "answer": q.get("answer", ""),
            "accepted_answers": q.get("accepted_answers", []),
            "explanation": str(q.get("explanation", "")).strip(),
        }

        if not item["question"]:
            continue

        if q_type == "true_false":
            question_text = item["question"].strip().rstrip('?.!')
            invalid_starters = ["what", "who", "where", "when", "how", "why", "which", "whom", "whose", "name", "list", "give", "identify", "describe", "explain", "define"]
            first_word = question_text.split()[0].lower() if question_text.split() else ""
            
            if first_word in invalid_starters:
                continue
            
            item["type"] = "true_false"
            item["question"] = question_text + "."
            item["choices"] = ["True", "False"]
            answer_value = str(item["answer"]).strip().lower()
            if answer_value in ["true", "t", "yes", "1"]: 
                item["answer"] = "True"
            else: 
                item["answer"] = "False"
            item["accepted_answers"] = [item["answer"].lower()]

        elif q_type == "mcq":
            item["type"] = "mcq"
            if not isinstance(item["choices"], list) or len(item["choices"]) < 2:
                item["choices"] = ["Option A", "Option B", "Option C", "Option D"]
            elif len(item["choices"]) < 4:
                while len(item["choices"]) < 4: 
                    item["choices"].append(f"Option {chr(65 + len(item['choices']))}")
            elif len(item["choices"]) > 4:
                item["choices"] = item["choices"][:4]
            
            answer_map = {"a": 0, "b": 1, "c": 2, "d": 3}
            answer_key = str(item["answer"]).strip().lower()
            if answer_key in answer_map and answer_key not in [c.lower() for c in item["choices"]]:
                item["answer"] = item["choices"][answer_map[answer_key]]
            elif item["answer"] not in item["choices"]:
                found = False
                for choice in item["choices"]:
                    if item["answer"].strip().lower() == choice.strip().lower():
                        item["answer"] = choice
                        found = True
                        break
                if not found: 
                    item["answer"] = item["choices"][0]
            if not item["accepted_answers"]: 
                item["accepted_answers"] = [item["answer"]]

        elif q_type == "identification":
            item["type"] = "identification"
            item["choices"] = []
            answer = str(item["answer"]).strip()
            
            if not answer and isinstance(q.get("accepted_answers"), list) and q.get("accepted_answers"):
                answer = str(q.get("accepted_answers")[0]).strip()
            
            words = answer.split()
            if len(words) > 3:
                answer = ' '.join(words[:3])
            
            item["answer"] = answer
            existing = [str(a).strip() for a in item["accepted_answers"] if a and len(str(a).strip()) >= 2]
            item["accepted_answers"] = list(set(existing + generate_answer_variations(answer)))

        elif q_type == "fill_blank":
            item["type"] = "fill_blank"
            question = item["question"]
            answer = str(item["answer"]).strip()
            
            if not answer and isinstance(q.get("accepted_answers"), list) and q.get("accepted_answers"):
                answer = str(q.get("accepted_answers")[0]).strip()
            
            blank_pattern = r'_{3,}|\[BLANK\]|\{BLANK\}'
            blanks = list(re.finditer(blank_pattern, question))
            
            if len(blanks) > 1:
                result_parts = []
                last_end = 0
                for i, blank_match in enumerate(blanks):
                    result_parts.append(question[last_end:blank_match.start()])
                    if i == 0:
                        result_parts.append('________')
                    last_end = blank_match.end()
                result_parts.append(question[last_end:])
                question = ''.join(result_parts)
            elif len(blanks) == 0:
                if answer and answer.lower() in question.lower():
                    idx = question.lower().index(answer.lower())
                    question = question[:idx] + '________' + question[idx + len(answer):]
                else:
                    question = question.rstrip('.?!,;') + ': ________.'
            
            item["question"] = question
            item["answer"] = answer
            item["choices"] = []
            existing = [str(a).strip() for a in item["accepted_answers"] if a and len(str(a).strip()) >= 2]
            item["accepted_answers"] = list(set(existing + generate_answer_variations(answer)))

        elif q_type == "matching":
            item["type"] = "matching"
            if not isinstance(item["choices"], dict): 
                item["choices"] = {"left": [], "right": []}

            # Use safe_parse_dict instead of manual try/except
            parsed_answer = safe_parse_dict(item["answer"])
            item["answer"] = parsed_answer

            left = item["choices"].get("left", [])
            right = item["choices"].get("right", [])
            if not left and not right and item["answer"]:
                left = [str(k).strip() for k in item["answer"].keys()]
                right = [str(v).strip() for v in item["answer"].values()]
            
            if len(left) < 2:
                continue
            else:
                right_shuffled = right.copy()
                random.shuffle(right_shuffled)
                item["choices"] = {
                    "left": [str(v).strip() for v in left], 
                    "right": [str(v).strip() for v in right_shuffled]
                }
                item["answer"] = {
                    str(k).strip(): str(v).strip() 
                    for k, v in item["answer"].items()
                }
        else:
            continue

        normalized.append(item)
    return normalized


def fallback_questions(topic, content, difficulty, question_types, num_questions, focus_area=None):
    question_types = [q for q in question_types if q not in ["flashcard"]]
    if not question_types: 
        question_types = ["mcq"]
    
    target = f"{topic} - {focus_area}" if focus_area else topic
    generated = []
    i = 0

    while len(generated) < num_questions:
        qtype = question_types[i % len(question_types)]

        if qtype == "mcq":
            generated.append({
                "question": f"What is a key concept related to {target}?",
                "type": "mcq",
                "choices": ["Core concept", "Random symbol", "Unrelated label", "Wrong topic"],
                "answer": "Core concept",
                "accepted_answers": ["core concept"],
                "explanation": f"Basic recall question about {target}."
            })
        elif qtype == "true_false":
            generated.append({
                "question": f"{target} involves fundamental concepts that can be studied systematically.",
                "type": "true_false",
                "choices": ["True", "False"],
                "answer": "True",
                "accepted_answers": ["true"],
                "explanation": "This is a declarative statement."
            })
        elif qtype in ["identification", "short_answer"]:
            generated.append({
                "question": f"What is the term for a key concept in {target}?",
                "type": "identification",
                "choices": [],
                "answer": "Concept",
                "accepted_answers": generate_answer_variations("Concept"),
                "explanation": "Short answer question."
            })
        elif qtype == "fill_blank":
            generated.append({
                "question": f"The primary concept of {target} is called __________.",
                "type": "fill_blank",
                "choices": [],
                "answer": "Concept",
                "accepted_answers": generate_answer_variations("Concept"),
                "explanation": "Fill in the blank."
            })
        elif qtype == "matching":
            generated.append({
                "question": "Match the terms with their descriptions.",
                "type": "matching",
                "choices": {
                    "left": ["Term 1", "Term 2", "Term 3"],
                    "right": [f"Related to {target}", "Basic understanding", "Practical use"]
                },
                "answer": {
                    "Term 1": f"Related to {target}",
                    "Term 2": "Basic understanding",
                    "Term 3": "Practical use"
                },
                "accepted_answers": [],
                "explanation": "Matching question."
            })
        i += 1
    return generated


def generate_quiz_questions(topic, content, difficulty, num_questions, question_types, focus_area=None):
    if not content:
        content = "General knowledge context."
    
    question_types = [q for q in question_types if q not in ['flashcard']]
    
    if not question_types:
        question_types = ["mcq"]

    type_examples_map = {
        "mcq": """
MCQ FORMAT (MUST follow exactly):
- Question MUST start with "What", "Which", "Who", "Where", "When"
- Exactly 4 choices in a JSON array
- One correct answer
Example: {"question": "What does CPU stand for?", "type": "mcq", "choices": ["Central Process Unit", "Central Processing Unit", "Computer Personal Unit", "Control Processing Utility"], "answer": "Central Processing Unit", "accepted_answers": ["central processing unit", "cpu"], "explanation": "CPU stands for Central Processing Unit."}""",
        
        "true_false": """
TRUE/FALSE FORMAT (MUST follow exactly):
- Question MUST be a DECLARATIVE STATEMENT ending with a period
- NEVER start with What/Why/How/Which/Who/Where/When
- It must be a STATEMENT that is True or False, NOT a question
- Answer must be exactly "True" or "False"
- choices must be ["True", "False"]
Example: {"question": "HTML is used to structure web pages.", "type": "true_false", "choices": ["True", "False"], "answer": "True", "accepted_answers": ["true"], "explanation": "HTML provides the structure of web pages."}""",
        
        "identification": """
IDENTIFICATION FORMAT (MUST follow exactly):
- Question MUST start with "What is the term for" or "What device is" or "What is"
- Answer MUST be 1 to 3 words only (a term, name, or short phrase)
- NEVER ask "why" or "how" or "explain"
- choices must be empty array []
- Provide multiple accepted_answers with variations
Example: {"question": "What is the term for a collection of related data stored electronically?", "type": "identification", "choices": [], "answer": "Database", "accepted_answers": ["database", "data base"], "explanation": "A database stores related data electronically."}""",
        
        "fill_blank": """
FILL IN THE BLANK FORMAT (MUST follow exactly):
- Question MUST have context BEFORE the blank
- Use exactly ONE blank with "________" (8 underscores)
- NEVER use multiple blanks in one question
- Answer must be a single term or short phrase (1-3 words)
- choices must be empty array []
- Provide multiple accepted_answers with variations
Example: {"question": "The brain of the computer is called __________.", "type": "fill_blank", "choices": [], "answer": "CPU", "accepted_answers": ["cpu", "central processing unit"], "explanation": "The CPU is considered the brain of the computer."}""",
        
        "matching": """
MATCHING FORMAT (MUST follow exactly):
- Minimum 3 pairs, maximum 5 pairs per question
- choices must be a JSON object with "left" and "right" arrays
- left = terms/names, right = definitions/descriptions
- Answer must be a JSON object mapping left items to right items
- The answer keys MUST exactly match the left array items (same text, no extra periods or punctuation)
Example: {"question": "Match Column A with Column B.", "type": "matching", "choices": {"left": ["HTML", "CSS", "Python", "Database"], "right": ["Structure of webpage", "Styling", "Programming Language", "Data storage"]}, "answer": {"HTML": "Structure of webpage", "CSS": "Styling", "Python": "Programming Language", "Database": "Data storage"}, "accepted_answers": [], "explanation": "Match each term to its description."}"""
    }
    
    type_examples = "\n".join([type_examples_map.get(t, "") for t in question_types if t in type_examples_map])

    types_upper = [t.upper().replace("_", " ") for t in question_types]
    types_json = [f'"{t}"' for t in question_types]
    
    if len(question_types) == 1:
        type_instruction = f"""
⛔⛔⛔ CRITICAL TYPE RESTRICTION ⛔⛔⛔
ALL {num_questions} questions MUST be of type: {types_upper[0]}
The "type" field in EVERY question object MUST be exactly: {types_json[0]}
DO NOT generate ANY other question types."""
    else:
        type_instruction = f"""
⛔⛔⛔ CRITICAL TYPE RESTRICTION ⛔⛔⛔
ONLY use these question types: {', '.join(types_upper)}
Valid "type" values are: {', '.join(types_json)}
Distribute the {num_questions} questions evenly among these {len(question_types)} types."""

    difficulty_instructions = {
        'easy': """
EASY DIFFICULTY:
- Extract questions DIRECTLY from the study content
- Use EXACT wording, definitions, facts from the material
- Keep questions simple and straightforward""",

        'medium': """
MEDIUM DIFFICULTY:
- 50% questions rephrased from content (not copied exactly)
- 50% situational questions applying concepts to new realistic scenarios
- Ask "why" and "how" not just "what\"""",

        'hard': """
HARD DIFFICULTY:
- DO NOT use the file content
- Use only your general knowledge of the topic
- Create novel scenarios requiring deep analysis
- Test misconceptions, edge cases, implications"""
    }

    difficulty_guidance = difficulty_instructions.get(difficulty.lower(), difficulty_instructions['medium'])

    focus_area_instruction = ""
    if focus_area and focus_area.strip():
        focus_area_instruction = f"""
FOCUS AREA: "{focus_area}"
ALL questions MUST be specifically about "{focus_area}".
Do NOT generate questions about other parts of the topic.
"""

    if difficulty.lower() == 'hard':
        base_prompt = f"""Generate exactly {num_questions} HARD difficulty quiz questions.

{difficulty_guidance}

{focus_area_instruction}

TOPIC: {topic}
Do NOT use any file content. Generate from your knowledge only.

{type_instruction}

{type_examples}

RULES:
1. Output ONLY a valid JSON array
2. Follow the EXACT formats shown above for each type
3. Provide accepted_answers for identification and fill_blank types
4. For matching: answer keys MUST exactly match left array items (no extra punctuation)

⚠️ CRITICAL COUNT REQUIREMENT:
You MUST generate exactly {num_questions} questions.
The JSON array MUST have exactly {num_questions} objects."""
    else:
        base_prompt = f"""Generate exactly {num_questions} {difficulty.upper()} difficulty quiz questions.

{difficulty_guidance}

{focus_area_instruction}

TOPIC: {topic}
STUDY CONTENT:
{content[:6000]}

{type_instruction}

{type_examples}

RULES:
1. Output ONLY a valid JSON array
2. Follow the EXACT formats shown above for each type
3. Provide accepted_answers for identification and fill_blank types
4. For matching: answer keys MUST exactly match left array items (no extra punctuation)

⚠️ CRITICAL COUNT REQUIREMENT:
You MUST generate exactly {num_questions} questions.
The JSON array MUST have exactly {num_questions} objects."""

    final_questions = []
    max_retries = 3
    retry_count = 0

    while len(final_questions) < num_questions and retry_count < max_retries:
        needed = num_questions - len(final_questions)
        
        if needed == num_questions:
            current_prompt = base_prompt
        else:
            current_prompt = base_prompt + f"""

⚠️ URGENT CORRECTION ⚠️
You only generated {len(final_questions)} valid questions. I need exactly {num_questions}.
Output a JSON array with EXACTLY {needed} MORE questions.
Only these types: {', '.join(types_json)}
For matching: answer keys MUST match left items exactly."""

        try:
            system_msg = f"You are a strict JSON API. Return valid JSON only. Only generate these types: {', '.join(types_json)}. Generate exactly the number requested."
            
            if "true_false" in question_types:
                system_msg += " For true_false: question MUST be a declarative STATEMENT ending with period, NEVER a question."
            if "matching" in question_types:
                system_msg += " For matching: the answer dict keys MUST exactly match the choices.left array items character-for-character. No extra periods or punctuation on keys."
            
            chat_completion = client.chat.completions.create(
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": current_prompt}
                ],
                model="llama-3.1-8b-instant",
                temperature=0.5 if difficulty.lower() == 'easy' else (0.6 if difficulty.lower() == 'medium' else 0.7),
            )

            raw_text = chat_completion.choices[0].message.content
            data = extract_json_array_or_object(raw_text)

            if data is None:
                retry_count += 1
                continue

            if isinstance(data, dict):
                for key in ["quiz", "questions", "data", "items"]:
                    if key in data and isinstance(data[key], list):
                        data = data[key]
                        break
                else:
                    for value in data.values():
                        if isinstance(value, list):
                            data = value
                            break

            if isinstance(data, list):
                new_questions = normalize_questions(data, allowed_types=question_types)
                
                existing_texts = {str(q.get("question", "")).strip().lower() for q in final_questions}
                for q in new_questions:
                    q_text = str(q.get("question", "")).strip().lower()
                    if q_text and q_text not in existing_texts:
                        final_questions.append(q)
                        existing_texts.add(q_text)
            else:
                pass
                
        except Exception as e:
            print(f"AI Generation Error on retry {retry_count + 1}: {e}")
            
        retry_count += 1

    if len(final_questions) < num_questions:
        needed = num_questions - len(final_questions)
        print(f"Warning: Padding with {needed} fallback questions.")
        fallbacks = fallback_questions(topic, content, difficulty, question_types, needed, focus_area)
        final_questions.extend(fallbacks)

    return final_questions[:num_questions]