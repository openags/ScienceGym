"""Keep the unobservable axial surface-fit coordinate at its search prior.

The visible terminal depth edge must still supply the measured axial position.
All original point-count, surface-fit, edge-visibility and 6 mm correction gates
remain in force. No missing endpoint is synthesized or accepted from the prior.
"""
import numpy as np

from distal_tweezer_observation import DistalTweezerObservation


class AxiallyAnchoredFit:
    def __init__(self, fitter, tip_center):
        self.fitter=fitter;self.tree=fitter.tree;self.center=np.asarray(tip_center)

    def refine(self, points, position, rotation):
        result=self.fitter.refine(points,position,rotation)
        if result is None:return None
        observed_rotation=np.asarray(result['rotation_matrix'])
        translation=np.asarray(result['position_m'])
        expected_tip=np.asarray(rotation)@self.center+np.asarray(position)
        fitted_tip=observed_rotation@self.center+translation
        shift=float(observed_rotation[:,0]@(expected_tip-fitted_tip))
        translation=translation+observed_rotation[:,0]*shift
        distance,_=self.tree.query((np.asarray(points)-translation)@observed_rotation)
        return dict(result,position_m=translation.tolist(),
            median_surface_distance_m=float(np.median(distance)),
            inlier_fraction=float(np.mean(distance<.0015)),
            score_m2=float(np.mean(np.minimum(distance,.005)**2)),
            unobservable_axial_fit_shift_removed_m=shift,
            axial_surface_fit_anchored_to_search_prior=True,
            axial_position_requires_observed_terminal_edge=True)


class AnchoredDistalObservation(DistalTweezerObservation):
    def __init__(self, scene):
        super().__init__(scene)
        self.fitters={side:AxiallyAnchoredFit(fitter,self.centers[side]) for side,fitter in self.fitters.items()}
