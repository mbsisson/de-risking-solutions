###############################################################################
# Functions for computing the separation step of the SOFTMAX-ADVERSARIAL algorithm.
# - get_phi_scale: compute the scale value for phi based on the parameter setting
# - define_phi_constraints: add constraints defining phi for a given feature and z variable
# - drsk_addCut_greedy: add a single Greedy cut for a given feature and z variable
# - drsk_addCut_quasiGreedy: add a single Quasi-Greedy cut for a given set of features and z variable
# - drsk_addMultiCuts_greedy: add multiple Greedy cuts for the top z variables based on their corresponding phi values
# - drsk_addMultiCuts_quasiGreedy: add multiple Quasi-Greedy cuts for the top z variables based on their corresponding phi values
#
# Blake Sisson mbs2246@columbia.edu
# 12/11/2026
###############################################################################
import math

def get_phi_scale(alldata, log, constraint_data):
    """Set the phi scale value based on the parameter setting.

    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    log : object
        Logging object for output messages.
    constraint_data : dict
        Dictionary containing the data for the given constraint.

    Returns
    -------
    float
        The scale value for phi, based on the parameter setting.
    """
    phi_scale = 1.0

    if alldata['algo_data']['phi_scale'] == 'percent_violation':
        phi_scale = max(constraint_data['RHS'], 1.0)
    elif alldata['algo_data']['phi_scale'] == 'scaled_abs_violation':
        phi_scale = constraint_data['coeff_inf-norm']
    else:
        log.joint('ERROR: invalid phi_scale: %s\n'%(phi_scale))

    return phi_scale


def define_phi_constraints(alldata, cutnum, feat_name, argmax_coeff, argmax_zsign):
    """Add constraints defining phi for the given feature (feat_name) and z variable (determined by coeff and zsign).
        phi_i(x|z) = [const_i - sum_j {coeff_ij * f_ij(x) * (1+z_ij)}]^+ / phi_scale, if feature is >=,
        phi_i(x|z) = [sum_j {coeff_ij * f_ij(x) * (1+z_ij)} - const_i]^+ / phi_scale, if feature is <=,
        phi_i(x|z) = |sum_j {coeff_ij * f_ij(x) * (1+z_ij)} - const_i| / phi_scale, if feature is ==


    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    cutnum : int
        The cut number for the current cut being added.
    feat_name : str
        The name of the feature (constraint) for which phi is being defined.
    argmax_coeff : float
        The coefficient value associated with the z variable for this cut.
    argmax_zsign : int
        The sign of the z variable for this cut (+1 or -1).

    Returns
    -------
    float
        Value of phi at current solution.
    """
    log = alldata['log']
    loud = alldata['loud']
    verbose = alldata['verbose']
    all_constr_data = alldata['prob_data']['all_constr_data']
    variables = alldata['prob_data']['variables']
    structure = alldata['struct_data']
    budget = structure['budget']

    # Retrieve cut data memory
    nonzero_phiQuadWeights = alldata['cut_data']['nonzero_phiQuadWeights']
    phiQuadWeights = alldata['cut_data']['phiQuadWeights']
    nonzero_phiLinWeights = alldata['cut_data']['nonzero_phiLinWeights']
    phiLinWeights = alldata['cut_data']['phiLinWeights']
    phiConstWeights = alldata['cut_data']['phiConstWeights']
    phiAbsValToggle = alldata['cut_data']['phiAbsValToggle']

    # Retrieve constraint data for the given feature
    constraint_data = all_constr_data[feat_name]
    sense = constraint_data['sense']

    # Current solution
    curr_soln = alldata['algo_data']['soln_vector_dict']

    # Record each term of phi for current solution as we go, to compute phi value at current soln
    curr_phi_terms = {}  

    # Get phi scale value
    phi_scale = get_phi_scale(alldata, log, constraint_data)

    # Set constant (LHS constant - RHS)
    phiConstWeights[(cutnum, feat_name)] = (constraint_data['constant'] - constraint_data['RHS']) / phi_scale
    if loud: log.joint("  - Defining constant (cut=%d, feat=%s)\n"%(cutnum, feat_name))
    curr_phi_terms['const'] = phiConstWeights[(cutnum, feat_name)]
    if verbose:
        log.joint("    DEBUG: (const - rhs) / phi_scale  = (%g - %g) / %g\n"%
                  (constraint_data['constant'], constraint_data['RHS'], phi_scale))

    # Set linear coefficients
    for var, var_coeff in constraint_data['lin_terms'].items():
        var_idx = variables[var]
        var_val = curr_soln.get(var, 0.0)
        nonzero_phiLinWeights.add((cutnum, feat_name, var_idx))
        phiLinWeights[(cutnum, feat_name, var_idx)] = var_coeff / phi_scale
        if loud: log.joint("  - Defining weight (cut=%d, feat=%s, var=%s)\n"%(cutnum, feat_name, var))
        curr_phi_terms[var] = phiLinWeights[(cutnum, feat_name, var_idx)] * var_val
        if verbose:
            log.joint("    DEBUG: (%g * %s) / %g\n"%(var_coeff, var, phi_scale))
            log.joint("           = %g  for %s = %g\n"%(curr_phi_terms[var], var, var_val))

    # Set quadratic coefficients
    for var_tuple, tuple_coeff in constraint_data['quad_terms'].items():
        v1, v2 = var_tuple[0], var_tuple[1]
        v1_idx, v2_idx = variables[v1], variables[v2]
        v1_val, v2_val = curr_soln.get(v1, 0.0), curr_soln.get(v2, 0.0)
        nonzero_phiQuadWeights.add((cutnum, feat_name, v1_idx, v2_idx))
        phiQuadWeights[(cutnum, feat_name, v1_idx, v2_idx)] = tuple_coeff / phi_scale
        if loud: log.joint("  - Defining weight (cut=%d, feat=%s, var1=%s, var2=%s)\n"%(cutnum, feat_name, v1, v2))
        curr_phi_terms[(v1, v2)] = phiQuadWeights[(cutnum, feat_name, v1_idx, v2_idx)] * v1_val * v2_val
        if verbose:
            log.joint("    DEBUG: (%g * %s * %s) / %g\n"%(tuple_coeff, v1, v2, phi_scale))
            log.joint("           = %g  for %s = %g, %s = %g\n"%(curr_phi_terms[(v1, v2)], v1, v1_val, v2, v2_val))

    # Scale zvar terms by error
    terms_list = structure['risky_coeffs'][argmax_coeff]['instances'][feat_name]
    for degree, var_data, sign in terms_list:
        if degree == 'linear':
            var = var_data
            var_idx = variables[var]
            var_val = curr_soln.get(var, 0.0)
            phiLinWeights[(cutnum, feat_name, var_idx)] *= 1 + argmax_zsign * budget
            curr_phi_terms[var] *= 1 + argmax_zsign * budget
            if verbose:
                log.joint("  DEBUG: %d * %g * %s term mutliplied by (1 + %g)\n"%(sign, argmax_coeff, var, argmax_zsign * budget))
                log.joint("         = %g  for %s = %g\n"%(curr_phi_terms[var], var, var_val))
        else:  #degree = 'quad'
            v1, v2 = var_data[0], var_data[1]
            v1_idx, v2_idx = variables[v1], variables[v2]
            v1_val, v2_val = curr_soln.get(v1, 0.0), curr_soln.get(v2, 0.0)
            phiQuadWeights[(cutnum, feat_name, v1_idx, v2_idx)] *= 1 + argmax_zsign * budget
            curr_phi_terms[(v1, v2)] *= 1 + argmax_zsign * budget
            if verbose:
                log.joint("  DEBUG: %d * %g * %s * %s term mutliplied by (1 + %g)\n"%(sign, argmax_coeff, v1, v2, argmax_zsign * budget))
                log.joint("         = %g  for %s = %g, %s = %g\n"%(curr_phi_terms[(v1, v2)], v1, v1_val, v2, v2_val))

    # Check if phi minus constraint is necessary and swap all signs for >= features
    if sense == '=':
        # phi is absolute value so DO need a minus constraint
        phiAbsValToggle[(cutnum, feat_name)] = 1
        if verbose:
            log.joint("  DEBUG: feature is equality, add phi Minus constraint (i.e., absolute value constraint)\n")
            log.joint("         phi = %g  at current soln\n"%curr_phi)
        curr_phi = abs(sum(curr_phi_terms.values()))  # Compute phi for current solution

    else:  # feature is inequality
        # phi is plus operator so DO NOT need a minus constraint
        phiAbsValToggle[(cutnum, feat_name)] = 0
        if verbose: 
            log.joint("  DEBUG: feature is inequality, no phi Minus constraint (i.e., ReLU constraint)\n")
            
        if sense == '>=' or sense == '>':
            # Violations are reversed so swap sign
            phiConstWeights[(cutnum, feat_name)] *= -1
            curr_phi_terms['const'] *= -1
            for var in constraint_data['lin_terms']:
                var_idx = variables[var]
                phiLinWeights[(cutnum, feat_name, var_idx)] *= -1
                curr_phi_terms[var] *= -1
            for var_tuple in constraint_data['quad_terms']:
                v1, v2 = var_tuple[0], var_tuple[1]
                v1_idx, v2_idx = variables[v1], variables[v2]
                phiQuadWeights[(cutnum, feat_name, v1_idx, v2_idx)] *= -1
                curr_phi_terms[(v1, v2)] *= -1
            if verbose: 
                log.joint("  DEBUG: feature is >= ineq, negate all data\n")

        curr_phi = max(0, sum(curr_phi_terms.values()))  # Compute phi for current solution

    return curr_phi


def drsk_addCut_greedy(alldata, argmax_feat, argmax_coeff, argmax_zsign):
    """Add a single Greedy cut for the given feature (argmax_feat) and z variable (determined by coeff and zsign).

    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    argmax_feat : str
        The name of the feature (constraint) for which the cut is being added.
    argmax_coeff : float
        The coefficient value associated with the z variable for this cut.
    argmax_zsign : int
        The sign of the z variable for this cut (+1 or -1).

    Returns
    -------
    float
        Value of violation of cut added at current solution.
    """
    log = alldata['log']
    verbose = alldata['verbose']

    # Increment cut number
    alldata['cut_data']['numcuts'] += 1

    # Retrieve cut data to add new cut to
    cutnum = alldata['cut_data']['numcuts']
    nonzero_cutweights = alldata['cut_data']['nonzero_cutweights']
    cutweights = alldata['cut_data']['cutweights']

    # 1. Set cut weights
    phi = alldata['algo_data']['Phi_max']
    nonzero_cutweights.add((cutnum, argmax_feat))
    cutweights[(cutnum, argmax_feat)] = 1
    log.joint("Cut #%d: feature weight (phi_i)\n"%cutnum)
    log.joint("  %s  %g  (%g)\n"%(argmax_feat, 1, phi))

    # 2. Define phi constraints
    cut_val = define_phi_constraints(alldata, cutnum, argmax_feat, argmax_coeff, argmax_zsign)
    Phi_L = alldata['algo_data']['Phi_L']
    violation = max(0, cut_val - Phi_L)
    if verbose:
        log.joint('DEBUG: evalphi=%g  cut_val=%g  (should match!)\n'%(phi, cut_val))
        log.joint('DEBUG: %g <-- violation of cut by current soln (Phi_L=%g, cut_val=%g)\n'%
                  (violation, Phi_L, cut_val))

    log.joint("Done adding cut using Greedy\n")
    return violation


def drsk_addCut_quasiGreedy(alldata, phis, argmax_coeff, argmax_zsign):
    """Add a single Quasi-Greedy cut for the given set of features (phis) and z variable (determined by coeff and zsign).

    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    phis : dict
        Dictionary of features (constraint names) and their corresponding phi values for which the cut is being added.
    argmax_coeff : float
        The coefficient value associated with the z variable for this cut.
    argmax_zsign : int
        The sign of the z variable for this cut (+1 or -1).

    Returns
    -------
    float
        Value of violation of cut added at current solution.
    """
    log = alldata['log']
    loud = alldata['loud']
    verbose = alldata['verbose']

    # Increment cut number
    alldata['cut_data']['numcuts'] += 1

    # Retrieve cut data to add new cut to
    cutnum = alldata['cut_data']['numcuts']
    nonzero_cutweights = alldata['cut_data']['nonzero_cutweights']
    cutweights = alldata['cut_data']['cutweights']

    # Compute sum of exponents
    alpha = alldata['algo_data']['alpha']
    sum_exp = 0.0
    for phi in phis.values():
        sum_exp += math.exp(alpha * phi)
    if verbose: log.joint('DEBUG: sum exp = %g\n'%(sum_exp))

    # 1. Compute and set cut weights (record phi them)
    log.joint("Cut #%d: feature weight (phi_i)\n"%cutnum)
    for feat_name, phi in phis.items():
        nonzero_cutweights.add((cutnum, feat_name))
        weight = math.exp(alpha * phi) / sum_exp
        cutweights[(cutnum, feat_name)] = weight
        log.joint("  %s  %g  (%g)\n"%(feat_name, weight, phi))

    if verbose:
        zero_feats = [feat_name for feat_name, phi in phis.items() if phi == 0]
        log.joint('  DEBUG: %d 0-weight feats)\n'%(len(zero_feats)))

    # 2. Define phi constraints, for each nonzero feature
    cut_val = 0.0 # accumlate value for cut as we go for debugging
    cut_phi_vals = {}  # store phi values *computed by cut* at current solution for each feature
    for feat_name, phi in phis.items():
        if loud:
            log.joint('  Defining phi constraints for feature %s\n'%feat_name)
        cut_phi = define_phi_constraints(alldata, cutnum, feat_name, argmax_coeff, argmax_zsign)
        cut_phi_vals[feat_name] = cut_phi
        if verbose:
            log.joint('  DEBUG: feature %s has evalphi=%g  cutphi=%g  (should match!)\n'%(feat_name, phi, cut_phi))
            cut_val += cutweights[(cutnum, feat_name)] * cut_phi

    # Evalute violation at current solution
    Phi_L = alldata['algo_data']['Phi_L']
    violation = max(0, cut_val - Phi_L)
    if verbose:
        log.joint('DEBUG: value of cut: (sum_i weight_i * phi_i for each feature i affected by greedy z)\n')
        for feat_name in phis.keys():
            w = cutweights[(cutnum, feat_name)]
            p = cut_phi_vals[feat_name]
            log.joint('       + %g * %g = %g \n'%(w, p, w*p))
        log.joint('DEBUG: %g <-- violation of cut by current soln (Phi_L=%g, cut_val=%g)\n'%(violation, Phi_L, cut_val))

    log.joint("Done adding cut using Quasi-Greedy\n")
    return violation


def drsk_addMultiCuts_Greedy(alldata):
    """Add multiple Greedy cuts based on the sorted z variables and their corresponding phi values.

    Parameters
    ----------
    alldata : dict
        Dictionary of all data.

    Returns
    -------
    float
        Worst violation among added cuts for current solution.
    """
    log = alldata['log']
    loud = alldata['loud']
    log.joint("Adding multiple Greedy cuts...\n")

    # Get phi data
    all_phi_data = alldata['algo_data']['all_phi_data']

    # Get sorted zvars
    sorted_zvars = all_phi_data['sorted_zvars']

    # Store maxPhi, to ignore insignificant cuts
    maxPhi = all_phi_data[sorted_zvars[0]]['maxPhi']

    # Cuts whose corresponding phi max is below this percent of maxPhi are deemed insignificant and not added
    phiThresh_percent = alldata['cut_data']['cut_phiThresh']

    # Record violation of current solution for each cut added
    violations = []

    count = 0
    max_ncuts = min(alldata['cut_data']['ncuts_add'], len(sorted_zvars))
    for i in range(max_ncuts):
        zvar = sorted_zvars[i]
        phi_data = all_phi_data[zvar]

        # Break if max phi of this zvar is too small
        maxPhi_z = phi_data['maxPhi']
        if maxPhi_z < phiThresh_percent * maxPhi:
            if loud: log.joint("  Stop adding cuts: maxPhi_z = %g < %g = %g * %g = phiThresh_percent * maxPhi\n"%(maxPhi_z, phiThresh_percent * maxPhi, phiThresh_percent, maxPhi))
            break

        # Get phi data
        argmax_feat_z = phi_data['argmax_feat']
        coeff = phi_data['coeff']
        argmax_zsign_z = phi_data['argmax_zsign']

        count += 1
        log.joint("Adding greedy cut for zvar=%s coeff=%g with phi=%g\n"%(zvar, coeff, maxPhi_z))
        violation = drsk_addCut_greedy(alldata, argmax_feat_z, coeff, argmax_zsign_z)
        violations.append(violation)

    log.joint("Done adding %d Greedy cuts.\n"%count)
    return max(violations)


def drsk_addMultiCuts_quasiGreedy(alldata):
    """Add multiple Quasi-Greedy cuts based on the sorted z variables and their corresponding phi values.

    Parameters
    ----------
    alldata : dict
        Dictionary of all data.

    Returns
    -------
    float
        Worst violation among added cuts for current solution.
    """
    log = alldata['log']
    loud = alldata['loud']
    log.joint("Adding multiple Quasi-Greedy cuts...\n")

    # Get phi data
    all_phi_data = alldata['algo_data']['all_phi_data']

    # Get sorted zvars
    sorted_zvars = all_phi_data['sorted_zvars']

    # Store maxPhi, to ignore insignificant cuts
    maxPhi = all_phi_data[sorted_zvars[0]]['maxPhi']

    # Cuts whose corresponding phi max is below this percent of maxPhi are deemed insignificant and not added
    phiThresh_percent = alldata['cut_data']['cut_phiThresh']

    # Record violation of current solution for each cut added
    violations = []

    count = 0
    max_ncuts = min(alldata['cut_data']['ncuts_add'], len(sorted_zvars))
    for i in range(max_ncuts):
        zvar = sorted_zvars[i]
        phi_data = all_phi_data[zvar]

        # Break if max phi of this zvar is too small
        maxPhi_z = phi_data['maxPhi']
        if maxPhi_z < phiThresh_percent * maxPhi:
            if loud: log.joint("  Stop adding cuts: maxPhi_z = %g < %g = %g * %g = phiThresh_percent * maxPhi\n"%(maxPhi_z, phiThresh_percent * maxPhi, phiThresh_percent, maxPhi))
            break

        # Get phi data
        phis = phi_data['phis']
        coeff = phi_data['coeff']
        argmax_zsign_z = phi_data['argmax_zsign']

        count += 1
        log.joint("Adding quasi-greedy cut for zvar=%s coeff=%g with phi=%g\n"%(zvar, coeff, maxPhi_z))
        violation = drsk_addCut_quasiGreedy(alldata, phis, coeff, argmax_zsign_z)
        violations.append(violation)

    log.joint("Done adding %d Quasi-Greedy cuts.\n"%count)
    return max(violations)