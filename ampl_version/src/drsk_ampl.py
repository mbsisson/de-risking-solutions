###############################################################################
# Functions for interacting with AmplPy:
# - drsk_store_vars: parsing modfile and storing problem and structure data
# - drsk_set_vars: saving and setting ampl variables
# - parse_ampl_constraint: parsing an expanded AMPL constraint expression into linear/quadratic polynomial data and extracting risky coefficient structure
# - drsk_readandstore_model: read and store problem and structure data from modfile
# - drsk_read_model: read problem into AMPL
# - drsk_init_cuts: add cut parameters, sets, variables, constraints, and objective term to AMPL model, and write resulting model to new file with '_cuts' appended to name
#
# Blake Sisson mbs2246@columbia.edu
# 12/15/2026
###############################################################################
import re
import sympy as sp
from decimal import Decimal
from drsk_filemanager import drsk_write_cutmodfile


def drsk_store_vars(alldata, var_dict={}):
    """
    Save all AMPL variable values into a Python dictionary.

    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    var_dict : dict, optional
        Dictionary to store variable values. If not provided, a new dictionary is created.

    Returns
    -------
    dict
        Maps variable names to dictionaries of index-value pairs.
        Scalar variables use None as their index.
    """
    ampl = alldata['algo_data']['ampl']

    for name, _ in ampl.get_variables():
        var = ampl.get_variable(name)

        if var.indexarity() == 0:
            var_dict[name] = {None: var.value()}
        else:
            try:
                values = var.get_values().to_dict()
            except TypeError as e:
                if "No indices and no values retrieved" in str(e):
                    continue
                raise
            var_dict[name] = values

    return var_dict


def drsk_set_vars(alldata, var_dict):
    """
    Restore variable values from a dictionary produced by drsk_store_vars().
    Variables or indices absent from the dictionary are left unchanged.

    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    var_dict : dict, optional
        Dictionary to store variable values. If not provided, a new dictionary is created.
    """
    ampl = alldata['algo_data']['ampl']

    for name, values in var_dict.items():
        try:
            var = ampl.get_variable(name)
        except KeyError:
            # Variable no longer exists in the current model.
            continue

        if var.indexarity() == 0:
            if None in values:
                var.set_value(values[None])
        else:
            if not values:
                continue
            var.set_values(values)


def parse_ampl_constraint(alldata, expression, constr_name):
    """
    Parse an expanded AMPL constraint expression into linear/quadratic
    polynomial data. Also extract risky coefficient structure.
    (Based on code from ChatGPT 9/21/2026)

    Parameters
    ----------
    alldata : dic
        Dictionary of all data
    expression : str
        Expanded AMPL constraint, e.g.
            "x5^2 - 2*x8*x5 + x8^2 >= 9.143040659"
    constr_name : str
        Constraint name, used only for error messages.

    Returns
    -------
    dict
        {
            "sense": "<=" or ">=" or "=",
            "RHS": float,
            "coeff_1-norm": float,
            "coeff_inf-norm": float,
            "constant": float,
            "lin_terms": {
                variable_name: (index, coefficient)
            },
            "quad_terms": {
                (variable1, variable2): (index, coefficient)
            }
        }
    """

    log = alldata['log']
    loud = alldata['loud']
    variables = alldata['prob_data']['variables']  # already populated
    structure = alldata['struct_data']

    # ------------------------------------------------------------
    # 0. Clean up expression
    # ------------------------------------------------------------
    # Splitting by the character
    parts = expression.split(':')
    
    # Error check
    if len(parts) !=  2:
        raise ValueError(f"Constraint {constr_name}: {expression} is missing or contains multiple colons.")
        
    # Return the text after the character and drop the semicolon
    expression = parts[1].removesuffix(";")

    # ------------------------------------------------------------
    # 1. Extract sense and RHS
    # ------------------------------------------------------------
    match = re.search(r"(<=|>=|=)", expression)
    if match is None:
        raise ValueError(
            f"Could not find constraint sense in {constr_name} : {expression!r}"
        )

    # Get sense
    sense = match.group(1)

    # Get raw lhs
    lhs_string = expression[:match.start()].strip()

    # Process rhs
    rhs_string = expression[match.end():].strip().removesuffix(";")
    try:
        rhs = float(rhs_string)
    except ValueError as exc:
        raise ValueError(
            f"Could not parse RHS {rhs_string!r} "
            f"for constraint {constr_name!r}"
        ) from exc

    # ------------------------------------------------------------
    # 2. Convert AMPL syntax to SymPy syntax
    #    Warning: won't work if variable names contain '.' or brackets
    # ------------------------------------------------------------
    lhs_string = lhs_string.replace("^", "**")

    # Find AMPL variable names appearing in the expression.
    variable_pattern = re.compile(r"\b(?:" + "|".join(map(re.escape, variables.keys())) + r")\b")
    variable_names = list(dict.fromkeys(variable_pattern.findall(lhs_string)))
    symbols = {v: sp.Symbol(v) for v in variable_names}
    try:
        polynomial = sp.Poly(
            sp.expand(sp.sympify(lhs_string, locals=symbols)),
            *symbols.values()
        )
    except Exception as exc:
        raise ValueError(
            f"Could not parse polynomial for constraint {constr_name!r}:\n"
            f"{lhs_string}"
        ) from exc

    # ------------------------------------------------------------
    # 3. Separate constant / linear / quadratic terms
    # ------------------------------------------------------------
    constant = float(polynomial.TC())  # get constant term
    riskyconstr_flag = 0  # records if constraint has any risky coefficients (i.e., it is a feature)

    lin_terms = {}
    quad_terms = {}
    for powers, coeff_str in polynomial.terms():

        degree = sum(powers)
        coeff = float(coeff_str)

        # Check if coefficient is risky, i.e., has more than decimal_risk_thresh decimal points
        riskyterm_flag = 0  # records if term has risky coefficient
        if abs(Decimal(str(coeff)).as_tuple().exponent) >= alldata['struct_data']['decimal_risk_thresh']:
            riskyconstr_flag = 1
            riskyterm_flag = 1

        # Constant term
        if degree == 0:
            continue

        # Linear term
        if degree == 1:
            var = variable_names[powers.index(1)]

            lin_terms[var] = coeff

        # Quadratic term
        elif degree == 2:
            vars_in_term = []

            for var, power in zip(variable_names, powers):
                vars_in_term.extend([var] * power)

            if len(vars_in_term) != 2:
                raise ValueError(
                    f"Unexpected quadratic term in constraint {constr_name!r}"
                )

            v1, v2 = sorted(vars_in_term)

            quad_terms[(v1, v2)] = coeff

        # Otherwise, problem
        else:
            raise ValueError(
                f"Constraint {constr_name!r} is not quadratic. "
                f"Found degree-{degree} term with powers {powers}."
            )
        
        # Store structure data if term has risky coefficient
        if riskyterm_flag:
            unsigned_coeff = abs(coeff)
            sign = 1 if coeff > 0.0 else -1

            riskycoeff_dict = structure['risky_coeffs'].get(unsigned_coeff)
            if riskycoeff_dict:
                # Coefficient already stored in risky_coeffs dictionary
                
                if riskycoeff_dict['instances'].get(constr_name):
                    # Coefficient already present in this constraint
                    if degree == 1:
                        riskycoeff_dict['instances'][constr_name].append(('linear', var, sign))
                    else:  #degree == 2
                        riskycoeff_dict['instances'][constr_name].append(('quad', (v1, v2), sign))
                else:
                    # First instance of coefficient in this constraint
                    if degree == 1:
                        riskycoeff_dict['instances'][constr_name] = [('linear', var, sign)]
                    else:  #degree == 2
                        riskycoeff_dict['instances'][constr_name] = [('quad', (v1, v2), sign)]

            else:
                # First instance of this coefficient
                riskycoeff_dict = structure['risky_coeffs'][unsigned_coeff] = {}
                riskycoeff_dict['index'] = index = structure['num_unique']
                riskycoeff_dict['zvar'] = 'z_' + str(index)
                riskycoeff_dict['instances'] = {}
                if degree == 1:
                    riskycoeff_dict['instances'][constr_name] = [('linear', var, sign)]
                else:  #degree == 2
                    riskycoeff_dict['instances'][constr_name] = [('quad', (v1, v2), sign)]
                structure['num_unique'] += 1

            if loud: 
                if degree == 1:
                    log.joint('    + coeff %g (str %s) of var %s in constr %s is deemed risky\n'%(coeff, coeff_str, var, constr_name))
                else:  #degree == 2
                    log.joint('    + coeff %g (str %s) of binomial %s in constr %s is deemed risky\n'%(coeff, coeff_str, (v1, v2), constr_name))
        
    # Update features number of risky constraints
    structure['numfeats'] += riskyconstr_flag

    # ------------------------------------------------------------
    # 4. Coefficient norms
    #    Note: Norms of ALL nonconstant polynomial coefficients: 
    #       linear + quadratic coefficients.
    # ------------------------------------------------------------
    coefficients = [
        coefficient
        for coefficient in lin_terms.values()
    ] + [
        coefficient
        for coefficient in quad_terms.values()
    ]

    if coefficients:
        coeff_1_norm = sum(abs(c) for c in coefficients)
        coeff_inf_norm = max(abs(c) for c in coefficients)
    else:
        coeff_1_norm = 0.0
        coeff_inf_norm = 0.0

    # ------------------------------------------------------------
    # 5. Return data dictionary
    # ------------------------------------------------------------
    if loud: log.joint('  - Read constraint %s. Feature=%d. Sense=%s. RHS=%g. inf-norm=%g. 1-norm=%g.\n'%(constr_name, riskyconstr_flag, sense, rhs, coeff_inf_norm, coeff_1_norm))

    return {
        "isfeature": riskyconstr_flag,
        "sense": sense,
        "RHS": rhs,
        "degree": degree,
        "coeff_1-norm": coeff_1_norm,
        "coeff_inf-norm": coeff_inf_norm,
        "constant": constant,
        "lin_terms": lin_terms,
        "quad_terms": quad_terms,
    }


def drsk_readandstore_model(alldata):
    """Read and store model data from AMPL.

    Parameters
    ----------
    alldata : dic
        Dictionary of all data
    """
    log = alldata['log'] 
    loud = alldata['loud']
    ampl = alldata['algo_data']["ampl"]
    log.joint("Reading model and storing structure using AMPL\n")

    # Set display precision to most precise
    ampl.set_option("gurobi_auxfiles", "rc")
    ampl.set_option("expand_precision", 0)

    # Read modfile with AMPL
    ampl.read(alldata['MODFILE'])
    log.joint(f"Read file {alldata['MODFILE']} with AMPL\n")

    # Get list of all variables
    variables = {}
    for var_data in ampl.get_variables():
        var_name = var_data[0]

        # Retrieve variable index
        match = re.search(r'\d+$', var_name)
        var_idx = int(match.group())
        variables[var_name] = var_idx

    # Retrieve problem data and structure of risky coefficients
    constraints = []
    features = []
    all_constr_data = alldata["prob_data"]['all_constr_data']
    counter = 0
    for constr_name, constr in ampl.get_constraints():
        counter += 1
        if loud: log.joint(' - attempting to read: %s\n'%constr_name)
        if loud: log.joint('   %s\n'%constr.expand())
        all_constr_data[constr_name] = parse_ampl_constraint(alldata, constr.expand(), constr_name)

        if counter % 50 == 0:
            print("Count: %d. Reading constraint: %s"%(counter, constr_name))

        constraints.append(constr_name)
        if all_constr_data[constr_name]['isfeature']:
            features.append(constr_name)

    # Save and display variables, constraints, and features
    alldata['prob_data']['variables'] = variables
    alldata['prob_data']['constraints'] = constraints
    alldata['struct_data']['features'] = features
    log.joint("Num of variables = " + str(len(variables)) + "\n")
    log.joint("Num of constraints = " + str(len(constraints)) + "\n")
    log.joint("Num of features = " + str(len(features)) + "\n")
    log.joint("Done reading model and storing structure data using AMPL\n")


def drsk_read_model(alldata):
    """Read problem into AMPL.
    
    Parameters
    ----------
    alldata : dic
        Dictionary of all data
    """
    log = alldata['log']
    ampl = alldata['algo_data']["ampl"]
    log.joint("Reading model using AMPL\n")

    # Read modfile with AMPL
    ampl.read(alldata['MODFILE'])
    log.joint(f"Read file {alldata['MODFILE']} with AMPL\n")

    # Get list of all variables
    variables = {}
    for var_data in ampl.get_variables():
        var_name = var_data[0]

        # Retrieve variable index
        match = re.search(r'\d+$', var_name)
        var_idx = int(match.group())
        variables[var_name] = var_idx

    # Retrieve constraints
    constraints = [constr_name for constr_name, _ in ampl.get_constraints()]

    # Save and display variables and constraints
    alldata['prob_data']['variables'] = variables
    alldata['prob_data']['constraints'] = constraints
    log.joint("Num of variables = " + str(len(variables)) + "\n")
    log.joint("Num of constraints = " + str(len(constraints)) + "\n")
    log.joint("Done reading model using AMPL\n")


def drsk_init_cuts(alldata):
    """Add cut parameters, sets, variables, constraints, and objective term to AMPL model,
        and write resulting model to new file with '_cuts' appended to name.
        
    Parameters
    ----------
    alldata : dic
        Dictionary of all data
    """
    log = alldata['log'] 
    loud = alldata['loud']
    ampl = alldata['algo_data']["ampl"]
    variables = alldata['prob_data']['variables']

    # Add parameters, sets, and variables for cuts
    cut_params_and_sets = '''\
        # PARAMETERS for exposure cuts and phi definitions
        param Theta;                                     # theta (risk aversion) objective parameter
        param numcuts;                                   # number of cuts to use
        set nonzero_cutweights dimen 2;                  # cut num, feature name
        param cutweights {nonzero_cutweights};           # cut weights for each cut and feature
        set var_inds;                                    # set for variable indicies (excluding artifical and dummy)
        set features;                                    # set of features
        set nonzero_phiQuadWeights dimen 4;              # (cut num, feature name, var name, var name)
        param phiQuadWeights {nonzero_phiQuadWeights};   # phi quadratic weight matrix for each cut and feature 
        set nonzero_phiLinWeights dimen 3;               # (cut num, feature name, var name)
        param phiLinWeights {nonzero_phiLinWeights};     # phi linear coefficients for each cut and feature
        param phiConstWeights {nonzero_cutweights};      # Constant terms for each feature (cut independent)
        param phiAbsValToggle {nonzero_cutweights};       # Toggle for whether the absolute value constraint is needed in phi definition for this cut and feature

        # VARIABLES for exposure cuts and phi definitions
        var PHI_L >= 0;                                  # Exposure variable in objective
        var cutPHI_L {cut in 1..numcuts} >= 0;           # Value of each cut, largest is PHI_L
        var phi {cut in 1..numcuts, features} >= 0;      # Value of phi_feature(x|z^t) for each cut, evaluated at current X
        var X {var_inds};                                # X = x, a little hack for indexing
        '''
    ampl.eval(cut_params_and_sets)

    # Initialize params and Sets
    ampl.get_set("var_inds").set_values(list(variables.values()))
    ampl.get_set("features").set_values(alldata['struct_data']['features'])
    ampl.get_parameter("Theta").set(0.0)
    ampl.get_parameter("numcuts").set(0)
    ampl.get_set("nonzero_cutweights").set_values(alldata['cut_data']['nonzero_cutweights'])
    ampl.get_parameter("cutweights").set_values(alldata['cut_data']['cutweights'])
    ampl.get_set("nonzero_phiQuadWeights").set_values(alldata['cut_data']['nonzero_phiQuadWeights'])
    ampl.get_parameter("phiQuadWeights").set_values(alldata['cut_data']['phiQuadWeights'])
    ampl.get_set("nonzero_phiLinWeights").set_values(alldata['cut_data']['nonzero_phiLinWeights'])
    ampl.get_parameter("phiLinWeights").set_values(alldata['cut_data']['phiLinWeights'])
    ampl.get_parameter("phiConstWeights").set_values(alldata['cut_data']['phiConstWeights'])
    ampl.get_parameter("phiAbsValToggle").set_values(alldata['cut_data']['phiAbsValToggle'])

    # Add dummy variables for indexing (needed becuase QPLIB hard coded variable indices)
    X_constraint = ''
    for var_name, var_idx in variables.items():
        X_constraint += 'defn_X%d: X[%d] = %s;\n'%(var_idx, var_idx, var_name)
    ampl.eval(X_constraint)

    # Add cut constraints and phi definition constraints
    cut_constraints = '''\
        # CONSTRAINTS for cuts
        Phicutrep {cut in 1..numcuts}: cutPHI_L[cut] >= sum {(cut, f) in nonzero_cutweights} cutweights[cut, f] * phi[cut, f];
        Phicut {cut in 1..numcuts}: PHI_L >= cutPHI_L[cut];

        # CONSTRAINTS for phi definition
        defn_phi {(cut, f) in nonzero_cutweights}:
            phi[cut, f] >= sum {(cut, f, i, j) in nonzero_phiQuadWeights} X[i] * phiQuadWeights[cut, f, i, j] * X[j] 
                        + sum {(cut, f, i) in nonzero_phiLinWeights} phiLinWeights[cut, f, i] * X[i]
                        + phiConstWeights[cut, f];
        defn_phi_absval {(cut, f) in nonzero_cutweights}:
            phi[cut, f] >= - (phiAbsValToggle[cut, f])
                        * (sum {(cut, f, i, j) in nonzero_phiQuadWeights} X[i] * phiQuadWeights[cut, f, i, j] * X[j] 
                        + sum {(cut, f, i) in nonzero_phiLinWeights} phiLinWeights[cut, f, i] * X[i]
                        + phiConstWeights[cut, f]);
        '''
    ampl.eval(cut_constraints)

    # Update objective function
    obj = ampl.get_objective("obj").expand()
    obj_expr = obj.split(':')[1].rstrip().lstrip().removesuffix(";")
    new_obj_expr = f"Theta * PHI_L + ({obj_expr})"
    ampl.eval('drop obj;')
    weighted_objective = f'''\
        # OBJECTIVE with exposure term
        minimize weighted_obj:    {new_obj_expr};
        '''
    ampl.eval(weighted_objective)
    ampl.eval('objective weighted_obj;')

    # Write the cut compatible model to a new .mod file
    drsk_write_cutmodfile(log, alldata['MODFILE'], ampl)

    log.joint('Added parameters, sets, variables, and constraints to model for cut compatibility\n\n')

