import unittest
import numpy as np
from ftir_switch_audit import activations


class SwitchHysteresis(unittest.TestCase):
    def setUp(self):
        self.t=np.arange(0,1.001,.001);self.q=np.zeros((len(self.t),4))
        self.q[:,1]=.0002
        self.intervals=[dict(key_index=1,start_s=.1,last_s=.2),dict(key_index=1,start_s=.4,last_s=.5)]

    def test_threshold_bounce_does_not_rearm(self):
        self.assertEqual(len(activations(self.intervals,self.t,self.q,.05,.00005)),1)

    def test_full_spring_return_rearms(self):
        self.q[(self.t>.25)&(self.t<.3),1]=.00005
        self.assertEqual(len(activations(self.intervals,self.t,self.q,.05,.00005)),2)

    def test_short_contact_does_not_activate(self):
        self.intervals[0]['last_s']=.149
        events=activations(self.intervals,self.t,self.q,.05,.00005)
        self.assertEqual([e['contact_started_s'] for e in events],[.4])

    def test_keys_latch_independently(self):
        self.intervals[1]['key_index']=2
        self.assertEqual([e['key_index'] for e in activations(self.intervals,self.t,self.q,.05,.00005)],[1,2])

    def test_incomplete_timeline_rejected(self):
        with self.assertRaises(ValueError):activations(self.intervals,self.t[::-1],self.q,.05,.00005)


if __name__=='__main__':unittest.main()
