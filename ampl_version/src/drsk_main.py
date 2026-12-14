###############################################################################
# Entry module for drsk code. Contains functions:
# - drsk_read_config: reads config file
# - drsk_read_instancefile: reads instance file
# - drsk_run: Runs SOFTMAX-ADVERSARIAL algorithm
# - drsk_run_srchfrontier: Runs the SOFTMAX-ADVERSARIAL algorithm with different Theta values to explore the cost-risk frontier
#
# Blake Sisson mbs2246@columbia.edu
# 12/09/2026
###############################################################################
import numpy as np
import matplotlib.pyplot as plt
from drsk_utils import breakexit
from drsk_versioner import stateversion
from drsk_init import drsk_clear_cuts, drsk_initialize, drsk_init_algoData, drsk_init_solver, drsk_init_solution
from drsk_filemanager import read_config, read_instancefile, drsk_read_solfile, drsk_write_cutfile, drsk_write_alldata, drsk_write_solfile
from drsk_ampl import drsk_read_model, drsk_readandstore_model, drsk_init_cuts
from drsk_gurobi import drsk_store_model
from drsk_algo import drsk_algoLoop


def drsk_read_config(log, filename):
    '''Call parser function to read given config file'''
    return read_config(log, filename)

def drsk_read_instancefile(log, filename):
    '''Call parser function to read given instance file'''
    return read_instancefile(log, filename)


def drsk_run(logger,
             param_file,
             mod_file,
             lp_file,
             sol_file,
             sol_file_out,
             cut_file_in,
             cut_file_out,
             ref_sol_file,
             param_override_dict=None):
    """Wrapper for the SOFTMAX-ADVERSARIAL algorithm.
    Does the following:
    1. Initializes all data for algorithm, model, and risk structure
    2. Reads the model and stores problem data and risk structure
    3. Adds cut placeholders to the model
    4. Initializes solution if a solution file is provided
    5. Runs the algorithm
    6. Writes cut and solution files
    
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

    # Initialize initial solution if a sol file is provided
    alldata['algo_data']['init_soln_dict'] = {varname: 0.0 for varname in alldata['prob_data']['variables']}
    
    # If non-empty solution file provided, read in solution and overwrite initial solution
    if sol_file != 'NONE':
        objval, input_dict = drsk_read_solfile(logger, alldata['SOLFILE'])
        if input_dict:
            alldata['algo_data']['soln_provided'] = 1

            # Overwrite variables from the solution file
            alldata['algo_data']['init_soln_dict'].update(input_dict)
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


def drsk_run_srchfrontier(logger,
                        param_file,
                        mod_file,
                        lp_file,
                        sol_file,
                        sol_file_out,
                        cut_file_in,
                        cut_file_out,
                        ref_sol_file,
                        param_override_dict=None):
    """Runs the SOFTMAX-ADVERSARIAL algorithm with different Theta values to explore the cost-risk frontier.
    Does the following:
    1. Initializes all data for algorithm, model, and risk structure
    2. Reads the model and stores problem data and risk structure
    3. Adds cut placeholders to the model
    4. Initializes solution if a solution file is provided
    5. LOOP
    6.   Doubles sqrt_xi and clears existing cuts
    7.   Runs the algorithm
    8.   Writes cut and solution files
    9. Plots cost-risk frontier
    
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

    drsk_init_solution(alldata['prob_data']['variables'])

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

    # Initialize initial solution if a sol file is provided
    alldata['algo_data']['init_soln_dict'] = {varname: 0.0 for varname in alldata['prob_data']['variables']}
    
    # If non-empty solution file provided, read in solution and overwrite initial solution
    if sol_file != 'NONE':
        objval, input_dict = drsk_read_solfile(logger, alldata['SOLFILE'])
        if input_dict:
            alldata['algo_data']['soln_provided'] = 1

            # Overwrite variables from the solution file
            alldata['algo_data']['init_soln_dict'].update(input_dict)
            alldata['algo_data']['cost'] = objval
            alldata['algo_data']['Phi_L'] = 0

    # Run algorithm with exponentially (^2) increasing sqrt_xi values
    Thetas = [0]
    costs = [0]  # include placeholder for initial cost
    Phi_maxs = [0]  # include placeholder for initial Phi_max
    summary_str = ""
    sqrt_xi = alldata['prob_data']['sqrt_xi']
    for p in range(0, 11):
        # Increase sqrt_xi by factor of 2
        alldata['prob_data']['sqrt_xi'] = sqrt_xi * (2 ** p)

        # Clear previous cuts
        drsk_clear_cuts(alldata)

        # Resent algo data and solver, then reread model TODO: should be called from drsk_ampl
        drsk_init_algoData(alldata, alldata['params'])
        drsk_init_solver(alldata, logger)
        alldata['algo_data']['ampl'].read(alldata['MODFILE'])
        # Readd cut placeholders to AMPL model
        try:
            drsk_init_cuts(alldata)
        except RuntimeError as e:
            logger.joint("Error adding cut placeholders to model: %s\n"%str(e))
            logger.joint(" --> File likely too large (%s)\n"%alldata['MODFILE'])
            return "An error occured: %s\nFile likely too large (%s)\n"%(str(e), alldata['MODFILE'])
        if alldata['breakpoints']: breakexit('Done adding cuts placeholders to model')

        # Run algorithm
        result_str = drsk_algoLoop(alldata)

        Theta = alldata['prob_data']['Theta']
        Thetas.append(Theta)
        cost = alldata['algo_data']['cost']
        costs.append(cost)
        Phi_max = alldata['algo_data']['Phi_max']
        Phi_maxs.append(Phi_max)

        summary_str += "=============================================================\n"
        summary_str += "Results for Theta = %g:\n"%(Theta)
        summary_str += result_str

        # Write cut file
        drsk_write_cutfile(alldata, cut_file_out)

        # Write solution file
        drsk_write_solfile(alldata, sol_file_out)

    # set initial cost and Phi_max
    costs[0] = alldata['algo_data'][0]['cost']
    Phi_maxs[0] = alldata['algo_data'][0]['Phi_max']

    # Result result string
    logger.joint("Finished drsk program.\n\n\n")
    logger.joint(summary_str)

    
    # plt.figure(figsize=(8, 6))
    # plt.plot(Phi_maxs, costs, marker='o', linestyle='-')  # Plot and connect the points
    # # Label each point with its corresponding Theta
    # for p, c, t in zip(Phi_maxs, costs, Thetas):
    #     plt.annotate(str(t), (p, c), xytext=(5, 5), textcoords='offset points')
    # plt.xlabel(r'$\Phi(x)$')
    # plt.ylabel(r'$c(x)$')
    # plt.title('Cost vs. Phi')
    # plt.grid(True)
    # plt.tight_layout()
    # plt.show()

    # Plot cost-risk frontier
    P = np.array(Phi_maxs)
    C = np.array(costs)
    T = np.array(Thetas)

    # Identify Pareto-efficient points (minimize both Phi_max and cost)
    frontier = np.ones(len(P), dtype=bool)
    for i in range(len(P)):
        dominated = (P <= P[i]) & (C <= C[i]) & ((P < P[i]) | (C < C[i]))
        frontier[i] = not np.any(dominated)

    # Sort frontier points by Phi_max for plotting
    idx = np.argsort(P[frontier])
    P_front = P[frontier][idx]
    C_front = C[frontier][idx]

    # Plot all points
    plt.figure(figsize=(8, 6))
    plt.scatter(P, C, alpha=0.5)

    # Connect only frontier points
    plt.plot(P_front, C_front, 'r-o', label='Risk-Cost frontier')

    # Label all points with their corresponding Theta
    for p, c, t in zip(P, C, T):
        plt.annotate("%.2f"%t, (p, c), xytext=(5, 5),
                    textcoords='offset points')

    plt.xlabel(r'$\Phi(x)$')
    plt.ylabel(r'$c(x)$')
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    plt.show()