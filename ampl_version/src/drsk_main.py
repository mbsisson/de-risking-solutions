###############################################################################
# Entry module for drsk code. Contains functions:
# - drsk_read_config: reads config file
# - drsk_read_instancefile: reads instance file
# - drsk_initialize: initializes all data for algorithm
# - drsk_start: ENTRY POINT. Prepares data, runs the algorithm and writes cut and solution files
#
# Blake Sisson mbs2246@columbia.edu
# 12/09/2026
###############################################################################
from amplpy import AMPL
from drsk_utils import breakexit
from drsk_versioner import stateversion
from drsk_filemanager import read_config, read_instancefile, drsk_read_paramfile, drsk_read_solfile, drsk_write_cutfile, drsk_read_cutfile, drsk_write_alldata, drsk_write_solfile
from drsk_ampl import drsk_read_model, drsk_readandstore_model, drsk_init_cuts
from drsk_solve import drsk_set_soln, drsk_check_soln, drsk_runSolver, drsk_runSolver_knitro
from drsk_gurobi import drsk_store_model
from drsk_algo import drsk_algoLoop
from drsk_separation import drsk_addMultiCuts_Greedy, drsk_addMultiCuts_quasiGreedy


def drsk_read_config(log, filename):
    '''Call parser function to read given config file'''
    return read_config(log, filename)

def drsk_read_instancefile(log, filename):
    '''Call parser function to read given instance file'''
    return read_instancefile(log, filename)


def drsk_initialize(logger,
                    param_file,
                    mod_file,
                    lp_file,
                    sol_file,
                    sol_file_out,
                    cut_file_in,
                    cut_file_out,
                    ref_sol_file,
                    param_override_dict=None):
    """Initilize all memory for alorithm.

    Parameters
    ----------
    logger : DanoLogger
        The logging object to use.
    param_file : str
        Parameter file path.
    mod_file : str
        Model file path.
    lp_file : str
        LP file path.
    sol_file : str
        Input solution file path.
    sol_file_out : str
        Output solution file path.
    cut_file_in : str
        Input cut file path.
    cut_file_out : str
        Output cut file path.
    ref_sol_file : str
        Reference solution file path.
    param_override_dict : dict, optional
        A dictionary of all parameter values to use instead of those in the parameter file.

    Returns
    -------
    dict
        A dictionary containing all data.
    """
    alldata = {}
    log = alldata['log'] = logger
    log.joint("Initializing all data...\n")

    # Store files
    alldata['MODFILE'] = mod_file
    log.joint("MODFILE %s\n"%alldata['MODFILE'])
    alldata['LPFILE'] = lp_file
    log.joint("LPFILE %s\n"%alldata['LPFILE'])
    alldata['SOLFILE'] = sol_file
    log.joint("SOLFILE %s\n"%alldata['SOLFILE'])
    alldata['SOLFILE_out'] = sol_file_out
    log.joint("SOLFILE_out %s\n"%alldata['SOLFILE_out'])
    alldata['CUTFILE_in'] = cut_file_in
    log.joint("CUTFILE_in %s\n"%alldata['CUTFILE_in'])
    alldata['CUTFILE_out'] = cut_file_out
    log.joint("CUTFILE_out %s\n"%alldata['CUTFILE_out'])
    alldata['PARAMFILE'] = param_file
    log.joint("PARAMFILE %s\n"%alldata['PARAMFILE'])
    alldata['REFSOLFILE'] = ref_sol_file
    log.joint("REFSOLFILE %s\n"%alldata['REFSOLFILE'])

    # Read parameters
    if param_override_dict:
        params = param_override_dict  # Use dictionary passed
    else:
        params = drsk_read_paramfile(log, alldata['PARAMFILE'])

    # Set log output levels
    alldata['loud'] = params['loud']
    alldata['verbose'] = params['verbose']
    alldata['breakpoints'] = params['breakpoints']

    # Initialize prob data
    alldata['prob_data'] = {}                          # All problem related data stored here
    alldata['prob_data']['lam_hi'] = params['lam_hi']  # Lambda hi parameter for choosing Theta automatically
    alldata['prob_data']['lam_lo'] = params['lam_lo']  # Lambda hi parameter for choosing Theta automatically
    alldata['prob_data']['xi'] = params['xi']          # Xi parameter for choosing Theta automatically
    alldata['prob_data']['constraints'] = []           # List of all constraints
    alldata['prob_data']['variables'] = {}             # Dictionary: variable name --> variable index (exluding artifical and dummy)
    alldata['prob_data']['all_constr_data'] = {}       # Dictionary: constraint name --> constraint data
    alldata['prob_data']['gurobimodel'] = None         # Gurobi object
    if params['theta'] == 'auto':                      # Theta is to be set automatically
        alldata['prob_data']['autoTheta'] = 1          
        alldata['prob_data']['Theta'] = 0.0
    else:                                              # Theta is to set to value provided
        alldata['prob_data']['autoTheta'] = 0
        alldata['prob_data']['Theta'] = float(params['theta'])

    # Initialize coefficient risk structure
    alldata['struct_data'] = {}                                                     # All risky coefficient structure data stored here
    alldata['struct_data']["numfeats"] = 0                                          # Number of features (constraints with risky coefficients)
    alldata['struct_data']['features'] = []                                         # List of features, i.e., constraint with risky coefficients
    alldata['struct_data']["risky_coeffs"] = {}                                     # Dictionary: coefficient --> coefficient data (index, zvar, instances)
    alldata['struct_data']['num_unique'] = 0                                        # Number of unique risky coefficients
    alldata['struct_data']['budget'] = params['budget']                             # Constraint error budget
    alldata['struct_data']['decimal_risk_thresh'] = params['decimal_risk_thresh']   # Number of decimal places coefficients need to be considered risky

    # Initialize cut data
    if alldata['CUTFILE_in'] != 'NONE':
        # Populate from input cutefile if provided.
        drsk_read_cutfile(alldata, alldata['CUTFILE_in'])
    else:
        alldata['cut_data'] = {}                                        # All cut related data stored here
        alldata['cut_data']['maxcuts'] = params['maxcuts']              # Maximum number of cuts
        alldata['cut_data']['ncuts_add'] = params['ncuts_add']          # Number of cuts to add to Master per iteration of algorithm
        alldata['cut_data']['cut_phiThresh'] = params['cut_phiThresh']  # Cuts whose corresponding phi max is below this percent of maxPhi are deemed insignificant
        alldata['cut_data']['numcuts'] = 0                              # Number of cuts to use in solve
        alldata['cut_data']['nonzero_cutweights'] = set()               # Set: (cut number, feat name) pairs with nonzero weight
        alldata['cut_data']['cutweights'] = {}                          # Dict: (cut number, feat name) --> weight
        alldata['cut_data']['nonzero_phiQuadWeights'] = set()           # Set: (cut number, feat name, var idx, var idx) tuples with nonzero weight
        alldata['cut_data']['phiQuadWeights'] = {}                      # Quadratic weights defining phi_i(.|z) for each cut. Dict: (cut number, feat name, var idx, var idx) --> coefficient * (1 + z)
        alldata['cut_data']['nonzero_phiLinWeights'] = set()            # Set: (cut number, feat name, var idx) tuples with nonzero weight
        alldata['cut_data']['phiLinWeights'] = {}                       # Linear weights defining phi_i(.|z) for each cut. Dict: (cut number, feat name, var idx) --> coefficient * (1 + z)
        alldata['cut_data']['phiConstWeights'] = {}                     # Constants defining phi_i(.|z). Dict: (cut number, feature name) --> constant
        alldata['cut_data']['phiMinusToggle'] = {}                      # Toggle for whether the minus constraint is needed in phi definition for this cut and feature. Dict: (cut number, feat name, var) --> 0/1

    # Define cut method to use
    if params['cut_method'] == 'greedy':
        alldata['cut_data']['cut_method'] = drsk_addMultiCuts_Greedy
    elif params['cut_method'] == 'quasi-greedy':
        alldata['cut_data']['cut_method'] = drsk_addMultiCuts_quasiGreedy
    else:
        log.joint("Invalid cut type %s\n"%params['cut_type'])

    # Initialize algorithm data (Note: extra greedy specific algo data defined in greedy Phi method)
    alldata['algo_data'] = {}                                               # All algorithm related data stored here
    alldata['algo_data']['ampl'] = AMPL()                                   # AMPL object  
    alldata['algo_data']['alpha'] = params['alpha']                         # alpha value (for softmax)
    alldata['algo_data']['phi_scale'] = params['phi_scale']                 # phi scale value, for scaling phi
    alldata['algo_data']['solver'] = params['solver']                       # Solver to use
    alldata['algo_data']['soln_vector_dict'] = {}                           # Solution dcitonary: variable name --> value
    alldata['algo_data']['all_vars'] = {}                                   # Dictionary of all variables (including artifical and dummy)
    alldata['algo_data']['Phi_L'] = 0.0                                     # Phi_L variable value
    alldata['algo_data']['Phi_max'] = 0.0                                   # Phi max of current solution
    alldata['algo_data']['cost'] = 0.0                                      # Cost value in objective
    alldata['algo_data']['iteration'] = 0                                   # Iteration number
    alldata['algo_data']['tol'] = params['tol']                             # Relative convergence tolerance
    alldata['algo_data']['maxits'] = params['maxits']                       # Maximum number of iterations
    alldata['algo_data']['PhiReduc'] = params['PhiReduc']                   # Percent Phi reduction for early convergence
    alldata['algo_data']['zerothresh'] = params['zerothresh']               # Tolerance for float to be considered zero
    alldata['algo_data']['solve_time_limit'] = params['solve_time_limit']   # Maximum solver time limit, if reached the algorithm exits
    alldata['algo_data']['solve_soln_limit'] = params['solve_soln_limit']   # Maximum solver solution limit, if reached the algorithm exits
    alldata['algo_data']['soln_provided'] = 0                               # Whether an initial solution is provided
    alldata['algo_data']['ref_soln_dict'] = {}                              # Reference solution dictionary: variable name --> value (including Phi_L and Phi_max)
    alldata['algo_data']['all_phi_data'] = {}                               # Save phi data for each z variable. Dict: zvar name --> (dictionary: maxPhi, argmax_feat, argmax_zsign, coeff)
                                                                            #                                          'sorted_zvars' --> list of zvars sorted by corresponding maxphi in descending order
    if params['solve_wrapper'] == 'knitro_options':
        alldata['algo_data']['solve_wrapper'] = drsk_runSolver_knitro
    else:
        alldata['algo_data']['solve_wrapper'] = drsk_runSolver

    # Initialize solver
    ampl = alldata['algo_data']['ampl']
    solver = alldata['algo_data']['solver']
    timelimit = alldata['algo_data']['solve_time_limit']
    solnlimit = alldata['algo_data']['solve_soln_limit']
    ampl.setOption('solver', solver)
    log.joint("Using solver: %s\n"%solver)

    # Gurobi specific options
    ampl.set_option('gurobi_auxfiles', "rc")
    sol_cmd = 'solutionlimit=' + str(solnlimit)
    out_cmd = 'outlev=1'
    time_cmd = 'timelimit=' + str(timelimit)
    file_cmd = 'writeprob=models/model.lp'
    ampl.set_option('gurobi_options', sol_cmd + ' ' + out_cmd + ' ' + time_cmd + ' ' + file_cmd)
    
    # Knitro specific options <-- Done inside solver wrapper
    # ampl.set_option('knitro_options', 'concurrent_solver=1 ms_enable=1 outlev=1')
    # Tell Knitro to write model to file
    # file_cmd = 'writeformat=lp writefile=models/model_' + str(alldata['algo_data']['iteration']) + '.lp'
    # ampl.set_option("knitro_options", file_cmd)

    log.joint("Done initializing all data.\n")
    return alldata


def drsk_start(logger,
               param_file,
               mod_file,
               lp_file,
               sol_file,
               sol_file_out,
               cut_file_in,
               cut_file_out,
               ref_sol_file,
               param_override_dict=None):
    """Wrapper for the SOFTMAX-ADVERSARIAL algorithm. ENTRY POINT for the program!
    Prepares all data (algorithm, model, structure), runs the algorithm, and writes cut and solution files.
    
    Parameters
    ----------
    logger : DanoLogger
        The logging object to use.
    param_file : str
        Parameter file path.
    mod_file : str
        Model file path.
    lp_file : str
        LP file path.
    sol_file : str
        Solution file path.
    sol_file_out : str
        Output solution file path.
    cut_file_in : str
        Input cut file path.
    cut_file_out : str
        Output cut file path.
    ref_sol_file : str
        Reference solution file path.
    param_override_dict : dict, optional
        A dictionary of all parameter values to use instead of those in the parameter file.
        
    Returns
    -------
    str
        A string indicating the result of the algorithm.
    """
    logger.joint("Start drsk program.\n")
    stateversion(logger)

    # Initialize problem data 
    alldata = drsk_initialize(logger,
                              param_file,
                              mod_file,
                              lp_file,
                              sol_file,
                              sol_file_out,
                              cut_file_in,
                              cut_file_out,
                              ref_sol_file,
                              param_override_dict)
    if alldata['breakpoints']: breakexit('Done initializing all data')

    # If no lp file, use AMPL to parse
    if lp_file == 'NONE':
        # Read problem into AMPL and store problem data and risk structure
        drsk_readandstore_model(alldata)

    # If lp file provided, use Gurobi to parse (FASTER!!!)
    else:
        # Read problem into AMPL
        drsk_read_model(alldata)
        if alldata['breakpoints']: breakexit('Done reading problem')

        # Store problem data and risk structure
        drsk_store_model(alldata)
        if alldata['breakpoints']: breakexit('Done parsing problem')

    # Add cut placeholders to AMPL model
    try:
        drsk_init_cuts(alldata)
    except RuntimeError as e:
        logger.joint("Error adding cut placeholders to model: %s\n"%str(e))
        logger.joint(" --> File likely too large (%s)\n"%alldata['MODFILE'])
        return "An error occured: %s\nFile likely too large (%s)\n"%(str(e), alldata['MODFILE'])
    if alldata['breakpoints']: breakexit('Done adding cuts placeholders to model')

    # Writing alldata to file, for debugging
    drsk_write_alldata(alldata, "alldata.json")

    # Initialize solution if a sol file is provided
    if sol_file != 'NONE':
        objval, input_dict = drsk_read_solfile(logger, alldata['SOLFILE'])

        if input_dict:
            alldata['algo_data']['soln_provided'] = 1

            # Initialize all variables to zero then overwrite those from the solution file
            alldata['algo_data']['soln_vector_dict'] = {varname: 0.0 for varname in alldata['prob_data']['variables']}
            alldata['algo_data']['soln_vector_dict'].update(input_dict)

            alldata['algo_data']['cost'] = objval
            alldata['algo_data']['Phi_L'] = 0

    # Initalize referense solution if provided
    if ref_sol_file != 'NONE':
        _, input_dict = drsk_read_solfile(logger, alldata['REFSOLFILE'])

        # Initialize all variables to zero then overwrite those from the solution file
        alldata['algo_data']['ref_soln_dict'] = {varname: 0.0 for varname in alldata['prob_data']['variables']}
        alldata['algo_data']['ref_soln_dict']['Phi_L'] = 0.0
        alldata['algo_data']['ref_soln_dict']['Phi_max'] = 0.0
        alldata['algo_data']['ref_soln_dict'].update(input_dict)

    # Run algorithm
    result_str = drsk_algoLoop(alldata)

    # Write cut file
    drsk_write_cutfile(alldata, cut_file_out)

    # Write solution file
    drsk_write_solfile(alldata, sol_file_out)

    # Check reference solution with added cuts TODO: need to define existing auxiliary variables for ref soln
    # if alldata['algo_data']['ref_soln_dict']:
    #     logger.joint("\nChecking reference solution...\n")
    #     drsk_set_soln(alldata, alldata['algo_data']['ref_soln_dict'])
    #     drsk_check_soln(alldata)

    # Result result string
    logger.joint("Finished drsk program.\n")
    return result_str


    