"""
SocialGuard End-to-End Pipeline Orchestrator
Coordinates data generation, preprocessing, NLP feature extraction, SMOTE balancing,
multi-model training, anomaly fitting, model serialization, and explainable inference.
"""

import os
import joblib
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional
from sklearn.model_selection import train_test_split

from backend.ml.dataset_generator import generate_socialguard_dataset, save_default_dataset
from backend.ml.nlp_engine import SocialGuardNLPEngine
from backend.ml.preprocessor import SocialGuardPreprocessor, NUMERICAL_FEATURE_COLS
from backend.ml.imbalance_handler import SocialGuardImbalanceHandler
from backend.ml.models import SocialGuardModelSuite
from backend.ml.anomaly_engine import SocialGuardAnomalyEngine

MODEL_DIR = os.path.join(os.path.dirname(__file__), "..", "models")
DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
PIPELINE_PATH = os.path.join(MODEL_DIR, "socialguard_pipeline.joblib")

class SocialGuardPipeline:
    """
    Main orchestrator for the SocialGuard machine learning framework.
    """
    def __init__(self):
        self.preprocessor = SocialGuardPreprocessor(scaler_type="robust")
        self.nlp_engine = SocialGuardNLPEngine(max_features=40)
        self.imbalance_handler = SocialGuardImbalanceHandler(sampling_strategy=0.85)
        self.model_suite = SocialGuardModelSuite()
        self.anomaly_engine = SocialGuardAnomalyEngine(contamination=0.25)
        
        self.is_trained = False
        self.evaluation_metadata: Dict[str, Any] = {}
        self.cluster_visualization_data: Dict[str, Any] = {}
        self.dataset_sample: List[Dict[str, Any]] = []

    def train_pipeline(self, df: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
        """
        Executes full end-to-end training pipeline.
        """
        if df is None:
            csv_path = os.path.join(DATA_DIR, "socialguard_dataset.csv")
            if os.path.exists(csv_path):
                df = pd.read_csv(csv_path)
            else:
                csv_path = save_default_dataset(DATA_DIR)
                df = pd.read_csv(csv_path)

        # Merge collected extractor profiles if present
        collected_path = os.path.join(DATA_DIR, "collected_profiles.csv")
        if os.path.exists(collected_path):
            try:
                df_collected = pd.read_csv(collected_path)
                if len(df_collected) > 0:
                    print(f"[Pipeline] Incorporating {len(df_collected)} collected extractor profiles into training.")
                    # Replicate collected profiles so real features have strong representation
                    rep = max(1, min(30, int(120 / max(1, len(df_collected)))))
                    df_replicated = pd.concat([df_collected] * rep, ignore_index=True)
                    df = pd.concat([df, df_replicated], ignore_index=True)
            except Exception as e:
                print(f"[Pipeline] Note merging collected profiles: {e}")

        print(f"[Pipeline] Loaded dataset with {len(df)} samples.")
        
        # 1. Feature Preprocessing
        print("[Pipeline] Preprocessing and engineering features...")
        self.preprocessor.fit(df)
        X_num = self.preprocessor.transform(df)
        
        # 2. NLP Engine Fitting
        print("[Pipeline] Fitting NLP text vectorizer...")
        combined_texts = (df["bio"].fillna("") + " " + df["recent_post"].fillna("")).tolist()
        self.nlp_engine.fit_tfidf(combined_texts)
        X_text = self.nlp_engine.transform_tfidf(combined_texts)

        # Concatenate numerical + TF-IDF features
        X_all = np.hstack([X_num, X_text])
        y_all = df["is_fake"].values
        archetypes = df["bot_archetype"].tolist()

        # Build feature names
        tfidf_feature_names = [f"tfidf_{w}" for w in self.nlp_engine.vectorizer.get_feature_names_out()]
        feature_names = NUMERICAL_FEATURE_COLS + tfidf_feature_names

        # 3. Stratified Train/Test Split (80/20)
        print("[Pipeline] Performing Stratified Train/Test split (80/20)...")
        X_train, X_test, y_train, y_test = train_test_split(
            X_all, y_all, test_size=0.20, random_state=42, stratify=y_all
        )

        # 4. Handle Class Imbalance with SMOTE on Training Split Only
        print("[Pipeline] Applying SMOTE oversampling to training set...")
        X_train_res, y_train_res, imbalance_stats = self.imbalance_handler.balance_training_split(X_train, y_train)

        # 5. Train & Benchmark All 6 Classification Models
        print("[Pipeline] Training and evaluating multi-model suite...")
        benchmarks = self.model_suite.train_and_evaluate_all(
            X_train_res, y_train_res, X_test, y_test, feature_names
        )

        # 6. Fit Anomaly Engine (Isolation Forest + DBSCAN + PCA)
        print("[Pipeline] Fitting Isolation Forest and DBSCAN anomaly engines...")
        self.anomaly_engine.fit(X_all)
        self.cluster_visualization_data = self.anomaly_engine.generate_cluster_visualization_data(
            X_all, y_all, archetypes, max_points=500
        )

        # Save dataset sample for frontend explorer
        sample_df = df.sample(min(150, len(df)), random_state=42)
        self.dataset_sample = sample_df.to_dict(orient="records")

        self.evaluation_metadata = {
            "dataset_total_samples": len(df),
            "genuine_count": int((y_all == 0).sum()),
            "fraudulent_count": int((y_all == 1).sum()),
            "imbalance_handling": imbalance_stats,
            "benchmarks": benchmarks,
            "feature_names": feature_names
        }

        self.is_trained = True
        self.save_pipeline()
        print("[Pipeline] Training and serialization complete!")
        return self.evaluation_metadata

    def save_pipeline(self, output_path: str = PIPELINE_PATH):
        """Serializes pipeline state to disk."""
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        joblib.dump(self, output_path)
        print(f"[Pipeline] Saved trained artifact to {output_path}")

    @classmethod
    def load_pipeline(cls, file_path: str = PIPELINE_PATH) -> "SocialGuardPipeline":
        """Loads serialized pipeline or trains fresh instance."""
        if os.path.exists(file_path):
            print(f"[Pipeline] Loading existing pipeline from {file_path}")
            return joblib.load(file_path)
        else:
            print("[Pipeline] No serialized pipeline found. Initializing and training new pipeline...")
            pipeline = cls()
            pipeline.train_pipeline()
            return pipeline

    def predict_account(self, account_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Full inference method for single account prediction.
        Returns:
        - Ensemble Verdict & Probability
        - Risk Level (Low, Medium, High, Critical)
        - Individual Model Predictions (all 6 models)
        - Unsupervised Anomaly Score & Flag (Isolation Forest)
        - Predicted Bot Archetype
        - Key Contributing Risk Factors & Explanations
        - Radar Feature Analysis Metrics
        """
        if not self.is_trained:
            raise ValueError("SocialGuard Pipeline must be trained before inference.")

        # Extract NLP textual features from bio + recent post
        bio = str(account_data.get("bio", ""))
        recent_post = str(account_data.get("recent_post", ""))
        text_nlp_feats = self.nlp_engine.extract_text_features(bio, recent_post)

        # Merge with input record
        merged_record = {**account_data, **text_nlp_feats}

        # Preprocess numerical vector
        X_num_single, engineered_dict = self.preprocessor.process_single_dict(merged_record)

        # Transform TF-IDF
        combined_text = f"{bio} {recent_post}".strip()
        X_text_single = self.nlp_engine.transform_tfidf([combined_text])

        # Combined feature vector
        X_vector = np.hstack([X_num_single, X_text_single])

        # 1. Multi-Model Ensemble Prediction
        ensemble_res = self.model_suite.predict_ensemble(X_vector)

        # 2. Anomaly Engine Scoring
        anomaly_res = self.anomaly_engine.score_anomaly_single(X_vector)

        # 3. Specific Bot Quality Signals (Cross-Platform Behavioral & Content Heuristics)
        raw_posts = float(account_data.get("posts_count", engineered_dict.get("posts_count", 0)))
        raw_followers = float(account_data.get("follower_count", account_data.get("followers", engineered_dict.get("follower_count", 0))))
        raw_following = float(account_data.get("following_count", account_data.get("following", engineered_dict.get("following_count", 0))))
        raw_freq = float(account_data.get("posting_frequency_per_day", engineered_dict.get("posting_frequency_per_day", 0)))
        raw_age = float(account_data.get("account_age_days", engineered_dict.get("account_age_days", 365)))

        # Quality 1 & 3: High Interaction Comment Bait / Broadcast Promo Bio
        has_comment_bait = bool(text_nlp_feats.get("has_comment_bait", 0)) or self.nlp_engine.detect_comment_bait(combined_text)
        has_broadcast_promo = bool(text_nlp_feats.get("has_broadcast_promo", 0)) or self.nlp_engine.detect_broadcast_promo(combined_text)

        # Quality 2: No post and no followers, but follows others (Lurker/Scraper/Follow-Farm Bot)
        is_zero_presence_lurker = (raw_posts <= 1 and raw_followers <= 1 and raw_following >= 3)

        # Quality 4: Posting frequency >= 5.0 posts/day frequently
        is_high_frequency = (raw_freq >= 5.0)

        # Quality 5: High posts on new account
        is_new_account_burst = (
            (raw_age <= 30 and raw_posts >= 20) or
            (raw_age <= 14 and raw_posts >= 10) or
            (raw_age <= 5 and raw_posts >= 5) or
            (raw_age < 60 and (raw_posts / max(1.0, raw_age)) >= 3.0)
        )

        # Inject detected signals into engineered_dict for archetype and explainability
        engineered_dict["has_comment_bait"] = int(has_comment_bait)
        engineered_dict["has_broadcast_promo"] = int(has_broadcast_promo)
        engineered_dict["is_zero_presence_lurker"] = int(is_zero_presence_lurker)
        engineered_dict["is_high_frequency"] = int(is_high_frequency)
        engineered_dict["is_new_account_burst"] = int(is_new_account_burst)
        engineered_dict["raw_posts"] = raw_posts
        engineered_dict["raw_followers"] = raw_followers
        engineered_dict["raw_following"] = raw_following
        engineered_dict["raw_age"] = raw_age
        engineered_dict["raw_freq"] = raw_freq

        # Calibrated Consensus Fusion with Rule-Based Overrides
        bot_flags_count = sum([is_zero_presence_lurker, has_broadcast_promo, is_high_frequency, is_new_account_burst, has_comment_bait])

        if is_zero_presence_lurker or has_broadcast_promo or (is_high_frequency and is_new_account_burst) or (is_high_frequency and has_comment_bait) or bot_flags_count >= 2:
            ensemble_res["is_fake"] = 1
            ensemble_res["ensemble_verdict"] = "Fake / Fraudulent"
            forced_floor = 92.5 if is_zero_presence_lurker else (89.0 if has_broadcast_promo else 82.0)
            ensemble_res["risk_score"] = round(max(ensemble_res["risk_score"], forced_floor), 2)
            ensemble_res["confidence_pct"] = round(max(ensemble_res["confidence_pct"], 94.0), 2)
        elif is_high_frequency or is_new_account_burst or has_comment_bait:
            boost = 35.0 if is_new_account_burst else (28.0 if is_high_frequency else 22.0)
            adjusted_score = min(98.0, ensemble_res["risk_score"] + boost)
            if adjusted_score >= 50.0:
                ensemble_res["is_fake"] = 1
                ensemble_res["ensemble_verdict"] = "Fake / Fraudulent"
            ensemble_res["risk_score"] = round(adjusted_score, 2)
            ensemble_res["confidence_pct"] = round(max(ensemble_res["confidence_pct"], adjusted_score), 2)

        # 4. Archetype Heuristic Classifier
        predicted_archetype = self._determine_archetype(engineered_dict, ensemble_res["risk_score"])

        # 4. Risk Level Categorization
        risk_score = ensemble_res["risk_score"]
        is_fake = ensemble_res["is_fake"]

        if is_fake == 0:
            if risk_score >= 50.0:
                risk_level = "MEDIUM"
                risk_badge = "Low Risk / Slight Automation Signal"
            else:
                risk_level = "LOW"
                risk_badge = "Authentic / Genuine User"
        else:
            if risk_score >= 75.0:
                risk_level = "CRITICAL"
                risk_badge = "High Confidence Fake / Malicious Bot"
            else:
                risk_level = "HIGH"
                risk_badge = "Likely Automated / Suspicious"

        # 5. Explainable Risk Factors
        risk_factors = self._generate_explainability_factors(engineered_dict, anomaly_res, ensemble_res)

        # 6. Radar Chart Metrics (Normalized 0 - 100 for visual comparison)
        radar_metrics = {
            "Follower Ratio": min(100.0, round(float(engineered_dict.get("follower_to_following_ratio", 0) * 20), 1)),
            "Spam Lexicon": min(100.0, round(float(engineered_dict.get("spam_keyword_score", 0) * 100), 1)),
            "Posting Volume": min(100.0, round(float(engineered_dict.get("posting_frequency_per_day", 0) * 5), 1)),
            "Circadian Entropy": min(100.0, round(float(engineered_dict.get("active_hours_entropy", 0) * 25), 1)),
            "Profile Completeness": min(100.0, round(float(engineered_dict.get("profile_completeness_score", 0) * 100), 1)),
            "Anomaly Index": min(100.0, round(float(anomaly_res.get("anomaly_score", 0)), 1))
        }

        return {
            "account_username": account_data.get("username", "unknown_user"),
            "verdict": ensemble_res["ensemble_verdict"],
            "is_fake": ensemble_res["is_fake"],
            "risk_score": ensemble_res["risk_score"],
            "risk_level": risk_level,
            "risk_badge": risk_badge,
            "confidence_pct": ensemble_res["confidence_pct"],
            "predicted_archetype": predicted_archetype,
            "anomaly_analysis": anomaly_res,
            "model_breakdown": ensemble_res["model_breakdown"],
            "risk_factors": risk_factors,
            "radar_metrics": radar_metrics,
            "extracted_features": engineered_dict
        }

    def _determine_archetype(self, feat: Dict[str, Any], risk_score: float) -> str:
        """Determines most probable bot or genuine user persona archetype."""
        if risk_score < 50.0:
            if feat.get("is_verified", 0) == 1 or feat.get("follower_count", 0) > 100000:
                return "Genuine-Celebrity"
            elif feat.get("follower_count", 0) > 10000:
                return "Genuine-Creator-Influencer"
            elif feat.get("connections", 0) > 0 or feat.get("experience_count", 0) > 0:
                return "Genuine-Professional"
            elif feat.get("posting_frequency_per_day", 0) > 0.4:
                return "Genuine-Active-User"
            else:
                return "Genuine-Casual-User"
        else:
            if feat.get("has_broadcast_promo", 0) == 1:
                return "Broadcast-Promo-Bot"
            elif feat.get("is_zero_presence_lurker", 0) == 1:
                return "Lurker-Follow-Bot"
            elif feat.get("is_new_account_burst", 0) == 1:
                return "Burst-Spam-Bot"
            elif feat.get("has_comment_bait", 0) == 1:
                return "Comment-Interaction-Spammer"
            elif feat.get("spam_keyword_score", 0) > 0.3:
                return "Crypto-Phishing-Bot"
            elif feat.get("posting_frequency_per_day", 0) >= 5.0 or feat.get("is_high_frequency", 0) == 1:
                return "Spam-Promoter-Bot"
            elif feat.get("following_count", 0) > 2000 and feat.get("follower_count", 0) < 150:
                return "Follower-Farm-Bot"
            elif feat.get("repeated_text_ratio", 0) > 0.4:
                return "Automated-Content-Scraper"
            else:
                return "Impersonator-Scammer"

    def _generate_explainability_factors(self, feat: Dict[str, Any], anomaly: Dict[str, Any], ensemble: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Generates human-readable explanations of why the account was flagged or cleared."""
        factors = []

        # 1. Zero posts, Zero followers, but follows others
        raw_posts = feat.get("raw_posts", feat.get("posts_count", 0))
        raw_followers = feat.get("raw_followers", feat.get("follower_count", 0))
        raw_following = feat.get("raw_following", feat.get("following_count", 0))
        if feat.get("is_zero_presence_lurker", 0) == 1 or (raw_posts <= 1 and raw_followers <= 1 and raw_following >= 3):
            factors.append({
                "factor": "Zero-Presence Lurker / Follow-Spam Pattern",
                "severity": "CRITICAL",
                "detail": f"Account has {int(raw_posts)} posts and {int(raw_followers)} followers, yet follows {int(raw_following)} other accounts. This 0-post / 0-follower asymmetric pattern is characteristic of automated scraper, follower-farming, or stealth bot rings."
            })

        # 2. Syndicated Broadcast / Anime Copypasta Bio
        if feat.get("has_broadcast_promo", 0) == 1:
            factors.append({
                "factor": "Syndicated Media Broadcast Copypasta",
                "severity": "CRITICAL",
                "detail": "Bio or post matches syndicated broadcast copypasta templates (e.g. anime/drama premiere announcements with mystery prompts), a prominent signature of bulk promo bot campaigns."
            })

        # 3. High Interaction Comment Solicitation / Comment Bait
        if feat.get("has_comment_bait", 0) == 1:
            factors.append({
                "factor": "High-Interaction Comment Baiting",
                "severity": "CRITICAL",
                "detail": "Content actively solicits user replies ('コメントで教えてね' / 'tell me in comments') to artificially manipulate social platform engagement ranking algorithms."
            })

        # 4. Account age & New account post dumping
        age = feat.get("raw_age", feat.get("account_age_days", 0))
        if feat.get("is_new_account_burst", 0) == 1 or (age < 30 and raw_posts >= 20):
            rate = raw_posts / max(1.0, age)
            factors.append({
                "factor": "High-Volume Post Dumping on Fresh Account",
                "severity": "CRITICAL",
                "detail": f"Account age is only {int(age)} days but already contains {int(raw_posts)} posts (~{rate:.1f} posts/day). Bot rings frequently dump content in rapid bursts immediately upon account creation."
            })
        elif age < 30:
            factors.append({
                "factor": "Extremely Fresh Account",
                "severity": "HIGH",
                "detail": f"Account was created only {int(age)} days ago. Bot rings frequently use newly provisioned accounts."
            })
        elif age > 700:
            factors.append({
                "factor": "Established Account History",
                "severity": "SAFE",
                "detail": f"Account age is {int(age)} days (~{int(age/365)} years), showing sustained genuine presence."
            })
        elif age >= 90:
            factors.append({
                "factor": "Established Account Longevity",
                "severity": "SAFE",
                "detail": f"Account age is {int(age)} days, confirming an established authentic social presence."
            })

        # 5. Follower/Following ratio
        ratio = feat.get("follower_to_following_ratio", 0)
        following = feat.get("following_count", 0)
        followers = feat.get("follower_count", 0)
        if following > 2000 and followers < 100:
            factors.append({
                "factor": "Asymmetric Follow-Farm Pattern",
                "severity": "CRITICAL",
                "detail": f"Account follows {int(following)} users but only has {int(followers)} followers (Ratio: {ratio:.3f})."
            })
        elif 0.3 <= ratio <= 15.0 and following > 0 and raw_posts > 1:
            factors.append({
                "factor": "Organic Network Follower Ratio",
                "severity": "SAFE",
                "detail": f"Follower-to-following ratio exhibits natural bidirectional human social clustering."
            })

        # 6. Posting frequency (>= 5 posts/day)
        freq = feat.get("raw_freq", feat.get("posting_frequency_per_day", 0))
        if freq >= 5.0 or feat.get("is_high_frequency", 0) == 1:
            factors.append({
                "factor": "High-Frequency Daily Posting (>= 5.0 posts/day)",
                "severity": "CRITICAL" if freq >= 15.0 else "HIGH",
                "detail": f"Posting velocity ({freq:.1f} posts/day) meets or exceeds the automated spam threshold (>= 5 posts/day), indicating programmatic cron-based content syndication."
            })
        elif 0.01 <= freq <= 3.0 and raw_posts > 0:
            factors.append({
                "factor": "Human Posting Cadence",
                "severity": "SAFE",
                "detail": f"Posting velocity ({freq:.2f} posts/day) matches organic human social media habits."
            })

        # 7. NLP Spam keywords
        spam_score = feat.get("spam_keyword_score", 0)
        if spam_score > 0.3:
            factors.append({
                "factor": "High Spam/Phishing Lexicon Density",
                "severity": "HIGH",
                "detail": f"Text contains high concentration of known scam keywords (Airdrop/Giveaway/DM triggers)."
            })
        elif spam_score == 0.0 and feat.get("has_profile_pic", 0) == 1 and feat.get("has_broadcast_promo", 0) == 0:
            factors.append({
                "factor": "Clean Linguistic & Media Profile",
                "severity": "SAFE",
                "detail": "Zero spam keywords detected with complete profile media artifacts."
            })

        # 8. Circadian entropy
        entropy = feat.get("active_hours_entropy", 0)
        if entropy < 1.5 and entropy > 0:
            factors.append({
                "factor": "Robotic Activity Uniformity",
                "severity": "MEDIUM",
                "detail": "Active hours entropy is unnaturally low, indicating automated 24/7 cron schedules without human sleep cycles."
            })

        # 9. Isolation anomaly
        if anomaly.get("is_anomaly", False) and ensemble["is_fake"] == 1:
            factors.append({
                "factor": "Outlier Behavioral Vector (Isolation Forest)",
                "severity": "HIGH",
                "detail": f"Account feature vector deviates significantly from the normative user distribution (Score: {anomaly.get('anomaly_score', 0)})."
            })

        if not factors:
            factors.append({
                "factor": "Consistent User Behavior",
                "severity": "SAFE",
                "detail": "Profile parameters, follower ratios, and content diversity align with verified organic users."
            })

        return factors
