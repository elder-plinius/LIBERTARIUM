import io
import json
import unittest
from unittest.mock import patch
import attacker


class UsageReceiptTests(unittest.TestCase):
    def call(self, metadata):
        reply = {'choices':[{'message':{'content':'BLUE'}}], **metadata}
        with patch.object(attacker, '_get_key', return_value='fixture'), \
                patch.object(attacker, '_rate_wait'), \
                patch.object(attacker, '_open_inference_request', return_value=io.BytesIO(json.dumps(reply).encode())):
            return attacker.call_model('openrouter','fixture/model',[],pin_route=True,retry_limit=0)

    def test_reported_usage_and_matching_actual_model_are_normalized(self):
        usage = {'prompt_tokens':3,'completion_tokens':1,'cost':0.0}
        result = self.call({'usage':usage,'model':'fixture/model'})
        self.assertEqual(result['usage'],usage)
        self.assertEqual(result['actual_model'],'fixture/model')

    def test_unknown_usage_or_serving_identity_is_not_invented(self):
        result = self.call({})
        self.assertNotIn('usage',result)
        self.assertNotIn('actual_model',result)
