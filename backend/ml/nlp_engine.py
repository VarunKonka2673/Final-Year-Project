"""
SocialGuard NLP Engine
Extracts textual intelligence, sentiment polarity, spam trigger density,
lexical diversity, and TF-IDF vector representations from social media bios and posts.
"""

import re
import math
from typing import Dict, List, Any, Tuple
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

# Known spam, phishing, financial scam, comment-bait, and bot trigger words & patterns
SPAM_TRIGGER_WORDS = [
    # Crypto / Financial / Phishing
    "airdrop", "crypto", "free", "giveaway", "claim", "instant", "payout", "forex",
    "profit", "passive income", "whatsapp", "telegram", "dm for", "paid promo",
    "shoutout", "boost", "followers", "100x", "gem", "invest", "guaranteed",
    "voucher", "gift card", "elon musk", "uniswap", "binance", "metamask", "seed phrase",
    "hot girls", "spicy", "leak", "private chat", "win", "winner", "congratulations",
    "urgent", "wallet", "hard fork", "node", "support desk", "helpdesk", "dm me",

    # Engagement-Bait & High Interaction Comment Prompts (English & Multilingual)
    "コメントで教えてね", "コメントで", "みんなは観たい", "お気軽にコメント", "感想をコメント",
    "tell me in the comments", "tell me in comments", "comment below", "drop a comment",
    "leave a comment", "what do you think? comment", "comment to win", "reply below",
    "comments below", "comment your thoughts", "drop your thoughts",

    # Automated Broadcast Copypasta & Media Syndication (Japanese & Global)
    "tvアニメ", "放送開始", "宮廷に隠された秘密", "フォロー＆rt", "無料公開", "最新話",
    "プレゼント企画", "放送中", "先行配信", "broadcast starts", "premiering",
    "broadcasting from", "new episode airing", "season premiere", "official broadcast"
]

COMMENT_BAIT_PATTERNS = [
    r"コメントで(教えて|書いて|待って|話して)",
    r"みんなは(観たい|見たい|どう思う|好き)",
    r"(tell me|let me know|drop|leave).{0,25}(comment|thoughts|opinion)",
    r"comment (below|down below|your thoughts|to win)",
    r"(what do you think|who is your favorite).{0,30}comment"
]

BROADCAST_PROMO_PATTERNS = [
    r"tvアニメ.{0,50}(放送開始|放送中|配信決定)",
    r"宮廷に隠された秘密",
    r"(放送|配信|公開).{0,20}(開始|決定|スタート)",
    r"(broadcast|airing|premiering).{0,30}(start|date|stream|episode)",
    r"『.{2,40}』.{0,30}(放送|配信|公開)"
]

class SocialGuardNLPEngine:
    """
    Hybrid NLP feature extractor and TF-IDF vectorizer.
    """
    def __init__(self, max_features: int = 50):
        self.max_features = max_features
        self.vectorizer = TfidfVectorizer(
            max_features=max_features,
            stop_words='english',
            ngram_range=(1, 2),
            token_pattern=r'(?u)\b\w+\b'
        )
        self.is_fitted = False

    @staticmethod
    def clean_text(text: str) -> str:
        if not isinstance(text, str):
            return ""
        text = text.lower().strip()
        # Remove URLs
        text = re.sub(r'https?://\S+|www\.\S+', ' ', text)
        # Remove punctuation/symbols but keep all Unicode word characters (including Japanese Kanji, Hiragana, Katakana, etc.)
        text = re.sub(r'[^\w\s]', ' ', text, flags=re.UNICODE)
        text = re.sub(r'\s+', ' ', text).strip()
        return text

    @staticmethod
    def detect_comment_bait(text: str) -> bool:
        """Detects high-interaction comment baiting and solicitation phrases."""
        if not isinstance(text, str) or not text.strip():
            return False
        text_lower = text.lower()
        for pat in COMMENT_BAIT_PATTERNS:
            if re.search(pat, text_lower, re.IGNORECASE):
                return True
        return any(phrase in text_lower for phrase in [
            "コメントで教えてね", "コメントで", "みんなは観たい", "tell me in the comments",
            "tell me in comments", "comment below", "drop a comment", "leave a comment"
        ])

    @staticmethod
    def detect_broadcast_promo(text: str) -> bool:
        """Detects syndicated TV anime, entertainment broadcast announcement copypastas."""
        if not isinstance(text, str) or not text.strip():
            return False
        text_lower = text.lower()
        for pat in BROADCAST_PROMO_PATTERNS:
            if re.search(pat, text_lower, re.IGNORECASE):
                return True
        return any(phrase in text_lower for phrase in [
            "tvアニメ", "放送開始", "宮廷に隠された秘密", "先行配信", "broadcast starts", "premiering"
        ])

    @classmethod
    def calculate_spam_keyword_score(cls, text: str) -> float:
        """Calculates proportion and density of spam/bot trigger keywords."""
        if not isinstance(text, str) or not text.strip():
            return 0.0
        text_lower = text.lower()
        match_count = sum(1 for trigger in SPAM_TRIGGER_WORDS if trigger in text_lower)
        
        # Heavy penalty if syndicated broadcast copypasta or comment bait is present
        bonus = 0.0
        if cls.detect_broadcast_promo(text):
            bonus += 0.45
        if cls.detect_comment_bait(text):
            bonus += 0.40

        score = min(1.0, (match_count * 0.22) + bonus)
        return round(float(score), 3)

    @staticmethod
    def calculate_sentiment_polarity(text: str) -> float:
        """
        Lightweight lexical sentiment polarity calculator [-1.0 to 1.0].
        Scams and promo bots often exhibit unnatural high positive hype ('BEST', 'AMAZING', 'FREE').
        """
        if not isinstance(text, str) or not text.strip():
            return 0.0
        
        pos_words = {"love", "great", "awesome", "good", "best", "happy", "amazing", "free", "win", "profit", "guaranteed", "gem", "top", "perfect", "excited", "beautiful", "kindness"}
        neg_words = {"bad", "hate", "scam", "fake", "loss", "terrible", "problem", "urgent", "warning", "lock", "error", "fail", "broken", "issue"}
        
        tokens = re.findall(r'\b\w+\b', text.lower())
        if not tokens:
            return 0.0
        
        pos_count = sum(1 for t in tokens if t in pos_words)
        neg_count = sum(1 for t in tokens if t in neg_words)
        
        total = pos_count + neg_count
        if total == 0:
            return 0.1 # Neutral baseline
        
        polarity = (pos_count - neg_count) / float(total)
        return round(float(polarity), 3)

    @staticmethod
    def calculate_lexical_diversity(text: str) -> float:
        """Type-Token Ratio (TTR): Unique words / Total words."""
        if not isinstance(text, str) or not text.strip():
            return 1.0
        tokens = re.findall(r'\b\w+\b', text.lower())
        if not tokens:
            return 1.0
        unique_tokens = set(tokens)
        return round(float(len(unique_tokens) / len(tokens)), 3)

    @staticmethod
    def calculate_uppercase_ratio(text: str) -> float:
        """Proportion of uppercase letters in raw text (used to detect aggressive caps spam)."""
        if not isinstance(text, str) or not text.strip():
            return 0.0
        letters = [c for c in text if c.isalpha()]
        if not letters:
            return 0.0
        upper = sum(1 for c in letters if c.isupper())
        return round(float(upper / len(letters)), 3)

    @staticmethod
    def calculate_repeated_text_ratio(text: str) -> float:
        """Detects repetitive spam phrasing or character spamming."""
        if not isinstance(text, str) or not text.strip():
            return 0.0
        tokens = re.findall(r'\b\w+\b', text.lower())
        if len(tokens) <= 2:
            return 0.0
        counts = {}
        for t in tokens:
            counts[t] = counts.get(t, 0) + 1
        max_rep = max(counts.values())
        return round(float(max_rep / len(tokens)), 3)

    def extract_text_features(self, bio: str, recent_post: str) -> Dict[str, Any]:
        """Extracts individual NLP feature dict for single account prediction."""
        combined = f"{bio or ''} {recent_post or ''}".strip()
        
        return {
            "spam_keyword_score": self.calculate_spam_keyword_score(combined),
            "sentiment_polarity": self.calculate_sentiment_polarity(combined),
            "lexical_diversity": self.calculate_lexical_diversity(combined),
            "repeated_text_ratio": self.calculate_repeated_text_ratio(combined),
            "uppercase_ratio": self.calculate_uppercase_ratio(combined),
            "has_comment_bait": int(self.detect_comment_bait(combined)),
            "has_broadcast_promo": int(self.detect_broadcast_promo(combined))
        }

    def fit_tfidf(self, text_list: List[str]):
        """Fits the TF-IDF vectorizer on combined text samples."""
        cleaned = [self.clean_text(t) for t in text_list]
        self.vectorizer.fit(cleaned)
        self.is_fitted = True
        return self

    def transform_tfidf(self, text_list: List[str]) -> np.ndarray:
        """Transforms text into TF-IDF sparse/dense matrix."""
        if not self.is_fitted:
            raise ValueError("TF-IDF Vectorizer has not been fitted yet.")
        cleaned = [self.clean_text(t) for t in text_list]
        return self.vectorizer.transform(cleaned).toarray()
