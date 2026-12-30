import streamlit as st
from google import genai
import json

def extract_supplier_details(quote_text):
    api_key = st.secrets["GEMINI_API_KEY"]
    client = genai.Client(api_key=api_key)

    prompt = f"""
You are helping an international supplier comparison tool.

Read the quotation text below and extract the supplier details.

Return ONLY valid JSON.
Do not add explanations.
Use exactly these keys:

supplier_name
country
product
unit_price
currency
minimum_order_quantity
delivery_days
payment_terms
incoterm
shipping_cost
other_notes
missing_information

Rules:
- If a value is missing, use null.
- If delivery is written as a range, choose the larger number.
- shipping_cost should be a number if clearly available, otherwise null.
- missing_information should be a list of missing important fields.

Quotation text:
{quote_text}
"""

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt
    )

    raw_text = response.text.strip()

    # Remove markdown code fences if Gemini adds them
    if raw_text.startswith("```"):
        raw_text = raw_text.replace("```json", "").replace("```", "").strip()

    data = json.loads(raw_text)
    client.close()
    return data